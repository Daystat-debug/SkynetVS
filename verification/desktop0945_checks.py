"""Desktop 0.9.45 Lab (`build101-lab-0945`) Stage A verification suite & 6x 125% DPI PNG renders.

Group 1 — Release 0.9.45 Integrity, AST `0 eval()` Guard & Sidecar Sync:
          `VERSION == "0.9.45"`, `0` CRLF across edited/new files, `0` bytes diff in all 14 frozen paths +
          extra frozen sources/C++ binaries/parity + `models/registry/*.json` (`sv.py models` `11/11 PASS`),
          byte-for-byte SHA-256 sync `ops/skynet_seed_daemon.py == seed-engine-v1/skynet_seed_daemon.py`,
          strict AST audit proving `0` `eval()` / `exec()` calls, and `0` `.exe` in `C:\\Project\\`.
Group 2 — Monolithic `LearningPage` Top-Pinned Layout (`100%` & `125% DPI`, `<= 2 px` spread across 6 pills),
          Non-Modal Checkpoint Manager (`set_checkpoint_pinned`, `.trash/` `delete` + 10 s `Undo`),
          `CoreChatPage` Dark-Glass Submenu `Снимки чекпоинтов (N) ▸` (`0` white frames), and
          `DiagnosticsPage` 5th Filter `Обучение сети` (`min_h <= 494 px` on `1280x552` at `100%` & `125% DPI`).
Group 3 — `8192 BPE` Tokenizer (+ `4096` Backwards Compatibility), `2400+` Unique Live Russian Lessons,
          Neutral + Paired `голос:ж / голос:м` Curriculum (`0` feminine meta-lessons, Cyrillic `в питоне`,
          everyday lexicon, crisp `Нет, я работаю полностью локально...`), Dual-Gender Validator &
          6-Topic Teacher 35B Rejection Audit into `seed_training_YYYY-MM-DD.log` (DLP-clean).
Group 4 — Pure-Stdlib Safe AST Neuro-Symbolic `<|calc|>...<|/calc|>` Engine (digits + Russian number words,
          `0` `eval()`, division-by-zero & power overflow guards, non-math false-positive immunity) +
          `resolve_active_tts_voice_gender_v2` & `< 0.1 ms` bidirectional `normalize_persona_gender_ru`.
Group 5 — Real CUDA GPU Training (`vocab_size=8192`, `SkynetVSEngine.exe --role core`, `0` `python.exe`):
          `Dropout = 0.08` (`train()` vs `0.0` in `eval()`), `label_smoothing = 0.04`, stratified `10%`
          `val_loss`, smart `Val-Loss Auto-Stop` (`auto_stopped_overfit_guard = True`), `no_repeat_ngram = 3`,
          `100%` accurate `<|calc|>` live exam (`125 * 10 = 1250`, `девять плюс восемь = 17`, `375 + 625 = 1000`),
          instant `Ж <-> М` persona switch with `0` retraining steps, `0.9.44` (`vocab_size=4096`) legacy
          checkpoint compatibility, and honest parking to `0.0 MiB VRAM`.
Group 6 — Live `.md` Guide (`docs/desktop/seed-lab-guide.md`) Auto-Guardian (`100%` button caption coverage,
          `0` unfilled `{{...}}` placeholders), Curriculum Viewer filter, Inline Checkpoint Arena `А vs Б`
          (`>= 20` unseen exam questions absent from `curriculum_cache.jsonl`), 5th daily operational log
          `seed_training_YYYY-MM-DD.log` in `DiagnosticsPage`, and 6 live `125% DPI` PNG renders.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import closing, contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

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
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QSizePolicy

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
    discover_own_skynet_seed_models,
    normalize_feminine_first_person_ru,
    normalize_persona_gender_ru,
    resolve_active_tts_voice_gender_v2,
)
from skynet.nlu.skynet_seed_curriculum_v2 import (
    STAGE0_BENCHMARK_PROBES,
    STAGE0_INTENT_TAGS,
    STAGE0_UNSEEN_EXAM_QUESTIONS,
    TEACHER_TOPIC_SPECS,
    build_stage0_seed_curriculum_v2,
    clear_teacher_lessons_v2,
    expand_lessons_for_training_v2,
    generate_teacher_lessons_via_core_v2,
    is_gender_specific_first_person_ru,
    load_teacher_lessons_v2,
    safe_eval_arithmetic_ast,
    solve_neuro_symbolic_math_ru,
    validate_seed_lesson_v2,
)
from skynet.nlu.skynet_seed_tokenizer_v2 import (
    CALC_CLOSE_TOKEN,
    CALC_OPEN_TOKEN,
    DEFAULT_STAGE0_VOCAB_SIZE,
    LEGACY_STAGE0_VOCAB_SIZE,
    SPECIAL_TOKENS_V1,
    SeedStreamDecoderV1,
    SkynetSeedTokenizerV1,
)
from skynet.nlu.skynet_seed_v2 import (
    DEFAULT_SEED_RUNTIME_MANIFEST,
    SkynetSeedTrainerClientV1,
    delete_frozen_checkpoint,
    list_arena_checkpoint_targets,
    list_frozen_seed_checkpoints,
    list_seed_training_daily_logs,
    read_seed_training_daily_log,
    render_seed_lab_guide_markdown,
    resolve_seed_engine_host_exe,
    restore_deleted_checkpoint,
    set_checkpoint_pinned,
)
from skynet.nlu.vram_governor_v2 import ENGINE_HOST_SHA256
from skynet.profile import runtime_dir, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import SurfaceMode

START_CLOCK = 1_798_732_800
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")
RUNTIME_SEED_DAEMON = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\seed-engine-v1\skynet_seed_daemon.py")
RUNTIME_COG_DAEMON = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\cognitive-engine-v2\cognitive_daemon.py")
EXPECTED_OVERFIT_NOTE_RU = (
    "Текущий учебник усвоен без зубрёжки (защита от переобучения). "
    "Добавьте новые уроки от Учителя перед дальнейшей тренировкой."
)
STRICT_PRIVACY_NO_RU = (
    "Нет, я работаю полностью локально и никогда не отправляю ваши файлы и переписку на чужие серверы."
)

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

EXTRA_FROZEN_0945 = [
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
    with tempfile.TemporaryDirectory(prefix="d0945-chk-", dir=base) as tmp:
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
    shell.stop_polling()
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
    h = k32.OpenProcess(0x1000, False, int(pid))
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


def _measure_learning_top_anchors(app: QApplication, lp) -> dict[str, dict[str, int]]:
    """Measure y-coordinates of page_title_label, top_tabs_host, and top-most visible card across all 6 pills."""
    card_order = (
        lp._seed_card,
        lp._memory_card,
        lp._sc_card,
        lp._alias_card,
        lp._ph_card,
        lp._q_card,
        lp._f_card,
        lp._ex_card,
    )
    coords: dict[str, dict[str, int]] = {}
    for key in ("all", "seed", "memory", "scenarios", "phrases", "queue"):
        lp.set_section_filter(key)
        lp.scroll.verticalScrollBar().setValue(0)
        _pump(app, 5)
        vp = lp.scroll.viewport()
        y_title = lp.page_title_label.mapTo(vp, QPoint(0, 0)).y()
        y_tabs = lp.top_tabs_host.mapTo(vp, QPoint(0, 0)).y()
        vis_cards = [c for c in card_order if c.isVisible()]
        assert vis_cards, f"No visible card on pill {key!r}!"
        y_card = min(c.mapTo(vp, QPoint(0, 0)).y() for c in vis_cards)
        coords[key] = {"title_y": int(y_title), "tabs_y": int(y_tabs), "card_y": int(y_card)}
    return coords


def _assert_zero_repeated_word_3grams(text: str) -> None:
    words = [w.lower().strip(".,!?;:«»\"'()—–") for w in text.split()]
    words = [w for w in words if len(w) >= 2]
    seen_3: set[tuple[str, str, str]] = set()
    for i in range(len(words) - 2):
        tri = (words[i], words[i + 1], words[i + 2])
        assert tri not in seen_3, f"Repeated 3-gram {tri} detected in answer: {text!r}"
        seen_3.add(tri)
    for i in range(len(words) - 3):
        assert not (words[i] == words[i + 2] and words[i + 1] == words[i + 3]), (
            f"Consecutive bigram stutter {(words[i], words[i + 1])} detected in answer: {text!r}"
        )


# ===========================================================================
# GROUP 1: Release 0.9.45 Integrity, AST `0 eval()` Guard & Sidecar Sync
# ===========================================================================

def check_group1_integrity_and_ast_safety(stand: Path) -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")[:3]) >= (0, 9, 45), (
        f"Expected VERSION >= '0.9.45', got {lab_release.VERSION!r}"
    )
    assert lab_release.VERSION in APP_VERSION

    # 1A. 0 bytes diff in all 14 frozen paths + extra frozen files + models/registry/*.json
    for rel in (*FROZEN_PATHS_14, *EXTRA_FROZEN_0945, "models/registry"):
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
    assert b"\r\n" not in (ROOT / "docs" / "desktop" / "seed-lab-guide.md").read_bytes()

    # 1C. Strict AST audit proving `0` `eval()` / `exec()` calls in Neuro-Symbolic & Seed modules
    audited_ast_files = (
        "src/skynet/nlu/skynet_seed_curriculum_v2.py",
        "src/skynet/nlu/skynet_seed_tokenizer_v2.py",
        "src/skynet/nlu/skynet_seed_v2.py",
        "src/skynet/nlu/cognitive_core_v2.py",
        "ops/skynet_seed_daemon.py",
    )
    for rel_py in audited_ast_files:
        src_txt = (ROOT / rel_py).read_text(encoding="utf-8")
        tree = ast.parse(src_txt, filename=rel_py)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name) and fn.id in ("eval", "exec"):
                    raise AssertionError(f"Forbidden {fn.id}() call in {rel_py}:L{node.lineno}")

    # 1D. Byte-for-byte SHA-256 sync for `ops/skynet_seed_daemon.py` & `ops/cognitive_daemon.py`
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

    # 1E. Verify pinned `SkynetVSEngine.exe` binary SHA-256, `models/registry/*.json` (`11/11`) & 0 Setup-0.9.45.exe
    host_exe = resolve_seed_engine_host_exe(assets_root=stand / "assets")
    assert host_exe is not None and host_exe.is_file(), "SkynetVSEngine.exe not found!"
    assert hashlib.sha256(host_exe.read_bytes()).hexdigest() == ENGINE_HOST_SHA256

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

    c_proj = Path(r"C:\Project")
    if c_proj.is_dir():
        root_exes = list(c_proj.glob("*.exe"))
        assert not root_exes, f"Forbidden .exe in C:\\Project\\: {root_exes}"
        if lab_release.VERSION == "0.9.45":
            assert not (c_proj / "SkynetVS-Installers" / "SkynetVS-Setup-0.9.45.exe").exists(), (
                "SkynetVS-Setup-0.9.45.exe must NOT be built on Stage A!"
            )

    return {
        "version": lab_release.VERSION,
        "frozen_diff_bytes": 0,
        "crlf_files": 0,
        "ast_eval_exec_calls": 0,
        "seed_daemon_sha256": seed_sha,
        "engine_host_sha256": ENGINE_HOST_SHA256,
        "models_verified": 11,
        "stage_a_no_setup_exe": True,
    }


# ===========================================================================
# GROUP 2: Monolithic `LearningPage` Top-Pinned Layout, Checkpoints & Submenu
# ===========================================================================

def _create_dummy_frozen_checkpoint(
    nursery_root: Path,
    ckpt_id: str,
    *,
    step: int,
    loss_v: float,
    val_loss_v: float,
    vocab_size: int = 8192,
    pinned: bool = False,
) -> Path:
    ck_dir = nursery_root / ckpt_id
    ck_dir.mkdir(parents=True, exist_ok=True)
    w_name = f"weights_step{step:04d}.pt"
    w_bytes = (f"dummy-pt-{ckpt_id}-{vocab_size}").encode("utf-8") * 256
    (ck_dir / w_name).write_bytes(w_bytes)
    tok = SkynetSeedTokenizerV1([], target_vocab_size=vocab_size)
    tok.save(ck_dir / "tokenizer.json")
    man = {
        "schema": "skynet-seed-manifest-v1",
        "id": ckpt_id,
        "display_name": f"Skynet-Seed v0.1 (шаг {step})",
        "badge_label": "Skynet-Seed v0.1 · Своя сеть",
        "format": "pytorch",
        "license": "SkynetVS-Own",
        "architecture": "SkynetSeedTransformerV1 · RoPE-GQA-SwiGLU",
        "stage": 0,
        "weights_file": w_name,
        "weights_sha256": hashlib.sha256(w_bytes).hexdigest(),
        "tokenizer_file": "tokenizer.json",
        "params_count": 12587904 if vocab_size == 8192 else 11015040,
        "vocab_size": vocab_size,
        "step": step,
        "tokens_seen": step * 1800,
        "loss_initial": 8.65,
        "loss_current": loss_v,
        "val_loss_initial": 8.68,
        "val_loss_current": val_loss_v,
        "immutable_checkpoint": True,
        "pinned": pinned,
    }
    (ck_dir / "seed_manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ck_dir


def check_group2_monolithic_learning_checkpoints_and_submenu(
    app: QApplication,
    assets: Assets,
    stand: Path,
) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0945-g2-" + token()[:8], now)
        prof = host.profile.path
        with closing(host):
            try:
                exp = shell.expanded
                lp = shell.learning_page
                cp = shell.chat_page
                dp = shell.diagnostics_page
                exp.resize(1180, 720)
                exp.show()
                exp.select_page("learning")
                _pump(app, 6)

                # 2A. Verify QSizePolicy.Maximum on banner & top_tabs_host + bottom stretch in QVBoxLayout(body)
                assert lp.banner_label.sizePolicy().verticalPolicy() == QSizePolicy.Maximum
                assert lp.top_tabs_host.sizePolicy().verticalPolicy() == QSizePolicy.Maximum
                body_lay = lp._body.layout()
                assert body_lay is not None and body_lay.count() >= 10
                last_item = body_lay.itemAt(body_lay.count() - 1)
                assert last_item is not None and last_item.spacerItem() is not None, (
                    "Expected trailing root.addStretch(1) spacer at bottom of LearningPage body layout!"
                )

                # Seed 1 memory fact ("memory with 1 fact" per specification!)
                lp._memory_store().add_fact("Единственный тестовый факт памяти для проверки вёрстки.", source="manual")
                lp.refresh_memory_view()
                lp.refresh_seed_lab_view()
                _pump(app, 5)
                assert lp.filter_buttons["memory"].text() == "Что я помню (1)"

                # Measure y-coordinates across all 6 pills BEFORE seed birth (`seed` in empty pre-birth state!)
                coords_100_pre = _measure_learning_top_anchors(app, lp)
                for field in ("title_y", "tabs_y", "card_y"):
                    vals = [coords_100_pre[k][field] for k in coords_100_pre]
                    spread = max(vals) - min(vals)
                    assert spread <= 2, f"100% DPI pre-birth vertical drift on {field}: {coords_100_pre} (spread={spread} px)"

                # 2B. Checkpoint Manager (`set_checkpoint_pinned`, `delete_frozen_checkpoint` -> `.trash/`, 10 s Undo, `size_mib`)
                nursery = runtime_dir(prof) / "skynet_seed_nursery"
                # Active seed + 4 frozen checkpoints (including a 0.9.44 vocab_size=4096 checkpoint!)
                _create_dummy_frozen_checkpoint(nursery, "skynet-seed-v0.1", step=640, loss_v=0.07, val_loss_v=0.31, vocab_size=8192)
                (nursery / "skynet-seed-v0.1" / "weights_latest.pt").write_bytes(b"dummy-live" * 256)
                man_live = json.loads((nursery / "skynet-seed-v0.1" / "seed_manifest.json").read_text(encoding="utf-8"))
                man_live.pop("immutable_checkpoint", None)
                man_live["id"] = "skynet-seed-v0.1"
                man_live["display_name"] = "Skynet-Seed v0.1"
                man_live["weights_file"] = "weights_latest.pt"
                (nursery / "skynet-seed-v0.1" / "seed_manifest.json").write_text(
                    json.dumps(man_live, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )

                c_old4096 = "skynet-seed-v0.1-step0320-legacy4096aa"
                c_s160 = "skynet-seed-v0.1-step0160-aaaa11112222"
                c_s480 = "skynet-seed-v0.1-step0480-bbbb33334444"
                c_s640 = "skynet-seed-v0.1-step0640-cccc55556666"
                _create_dummy_frozen_checkpoint(nursery, c_old4096, step=320, loss_v=0.14, val_loss_v=0.0, vocab_size=4096)
                _create_dummy_frozen_checkpoint(nursery, c_s160, step=160, loss_v=0.82, val_loss_v=0.94, vocab_size=8192)
                _create_dummy_frozen_checkpoint(nursery, c_s480, step=480, loss_v=0.11, val_loss_v=0.36, vocab_size=8192)
                _create_dummy_frozen_checkpoint(nursery, c_s640, step=640, loss_v=0.07, val_loss_v=0.31, vocab_size=8192)

                ckpts = list_frozen_seed_checkpoints(prof)
                assert len(ckpts) == 4
                assert all("size_mib" in c and isinstance(c["pinned"], bool) and c["size_mib"] > 0.0 for c in ckpts), ckpts

                # Pin 2 checkpoints (`c_s640` and `c_old4096`)
                assert set_checkpoint_pinned(prof, c_s640, True) is True
                assert set_checkpoint_pinned(prof, c_old4096, True) is True
                lp.set_section_filter("seed")
                lp.refresh_seed_lab_view()
                _pump(app, 5)
                assert len(lp._seed_ckpt_row_widgets) == 4
                pinned_rows = [r for r in lp._seed_ckpt_row_widgets if r.btn_pin.isChecked()]
                assert len(pinned_rows) == 2
                assert all(r.btn_pin.text() == "★ Закреплён" for r in pinned_rows)

                # Measure y-coordinates AFTER seed birth as well
                coords_100_post = _measure_learning_top_anchors(app, lp)
                for field in ("title_y", "tabs_y", "card_y"):
                    vals = [coords_100_post[k][field] for k in coords_100_post]
                    assert max(vals) - min(vals) <= 2, f"100% DPI post-birth drift on {field}: {coords_100_post}"

                # Delete `c_s160` via UI row button -> moves to `.trash/`, shows 10 s Undo bar, restores 1:1!
                lp.set_section_filter("seed")
                _pump(app, 3)
                row_160 = next(r for r in lp._seed_ckpt_row_widgets if r.checkpoint_id == c_s160)
                QTest.mouseClick(row_160.btn_delete, Qt.LeftButton)
                _pump(app, 4)
                assert len(list_frozen_seed_checkpoints(prof)) == 3
                assert (nursery / ".trash").is_dir() and any((nursery / ".trash").iterdir())
                assert lp.seed_ckpt_undo_bar.isVisible() is True
                assert "Чекпоинт удалён" in lp.seed_ckpt_undo_label.text()
                assert lp.btn_restore_seed_ckpt.text() == "Восстановить"
                assert lp._seed_ckpt_undo_timer.interval() == 10_000

                QTest.mouseClick(lp.btn_restore_seed_ckpt, Qt.LeftButton)
                _pump(app, 4)
                assert lp.seed_ckpt_undo_bar.isVisible() is False
                assert len(list_frozen_seed_checkpoints(prof)) == 4
                assert (nursery / c_s160 / "seed_manifest.json").is_file()

                # Also verify direct Python API `delete_frozen_checkpoint` + `restore_deleted_checkpoint`
                del_doc = delete_frozen_checkpoint(prof, c_s480)
                assert del_doc is not None and del_doc["checkpoint_id"] == c_s480
                assert restore_deleted_checkpoint(prof, str(del_doc["trash_token"])) is True
                assert len(list_frozen_seed_checkpoints(prof)) == 4

                # 2C. CoreChatPage.build_model_picker_menu() dark-glass submenu `Снимки чекпоинтов (2) ▸`
                exp.select_page("chat")
                cp.ensure_open()
                _pump(app, 4)
                menu = cp.build_model_picker_menu()
                top_actions = [a for a in menu.actions() if not a.isSeparator()]
                top_texts = [a.text() for a in top_actions]
                assert "Своя сеть · Skynet-Seed v0.1" in top_texts, top_texts
                star_top = [t for t in top_texts if t.startswith("★ Своя сеть · ")]
                assert len(star_top) == 2, f"Expected 2 pinned checkpoints in main menu, got: {top_texts}"
                sub_act = next((a for a in top_actions if a.menu() is not None), None)
                assert sub_act is not None and sub_act.text() == "Снимки чекпоинтов (2) ▸", top_texts
                sub_menu = sub_act.menu()
                assert isinstance(sub_menu, QMenu)
                sub_texts = [a.text() for a in sub_menu.actions()]
                assert len(sub_texts) == 2, sub_texts

                # Verify dark-glass backdrop & 0 white border pixels on BOTH menu and sub_menu!
                for m_tag, m_obj in (("main_menu", menu), ("sub_menu", sub_menu)):
                    assert m_obj.testAttribute(Qt.WA_TranslucentBackground) is True
                    assert getattr(m_obj, "_dark_menu_backdrop_filter", None) is not None
                    m_obj.ensurePolished()
                    m_obj.adjustSize()
                    m_obj.resize(m_obj.sizeHint())
                    m_obj.show()
                    _pump(app, 4)
                    mw, mh = max(1, m_obj.width()), max(1, m_obj.height())
                    m_img = QImage(mw, mh, QImage.Format_ARGB32)
                    m_img.fill(Qt.transparent)
                    with QPainter(m_img) as painter:
                        m_obj.render(painter, QPoint(0, 0))
                    m_obj.hide()
                    corners = [
                        QColor.fromRgba(m_img.pixel(x, y)).alpha()
                        for x, y in ((0, 0), (mw - 1, 0), (0, mh - 1), (mw - 1, mh - 1))
                    ]
                    assert corners == [0, 0, 0, 0], f"{m_tag} corners not transparent: {corners}"
                    mid = QColor.fromRgba(m_img.pixel(mw // 2, min(8, mh - 2)))
                    assert mid.red() < 40 and mid.green() < 55 and mid.blue() < 70, (
                        f"{m_tag} leaked white/light background: {mid.getRgb()}"
                    )
                menu.deleteLater()

                # 2D. DiagnosticsPage 5th filter `Обучение сети` + 1280x552 height budget <= 494 px across all 8 pages
                assert "seed_training" in dp._trace_filter_buttons
                assert dp.btn_trace_filter_seed.text() == "Обучение сети"
                exp.set_workarea(QRect(0, 0, 1280, 552))
                min_h_100: dict[str, int] = {}
                for pk in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pk)
                    _pump(app, 3)
                    mh = exp.minimumSizeHint().height()
                    min_h_100[pk] = mh
                    assert mh <= 494, f"100% DPI 1280x552 min_h={mh} > 494 on {pk!r}"
                assert list(prof.iterdir()) != []  # chat.sqlite3 in prof, verify 0 subdirs for R42:
                assert not [p for p in prof.iterdir() if p.is_dir()], f"R42 violation: {list(prof.iterdir())}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # 2E. True 125% DPI subprocess check for <= 2 px top-anchor stability across all 6 pills + min_h <= 494 px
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
        "import desktop0945_checks as d45\n"
        "from PySide6.QtCore import QRect\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([])\n"
        f"assets = d45._find_assets(Path({str(stand)!r}))\n"
        "now = [d45.START_CLOCK]\n"
        "with d45._isolated_lab():\n"
        "    host, desk, shell = d45._make_shell(app, assets, 'dpi125-d0945', now)\n"
        "    with closing(host):\n"
        "        exp = shell.expanded; lp = shell.learning_page\n"
        "        exp.resize(1180, 720); exp.show(); exp.select_page('learning'); d45._pump(app, 6)\n"
        "        lp._memory_store().add_fact('Тест 125% DPI одного факта.', source='manual')\n"
        "        lp.refresh_memory_view(); lp.refresh_seed_lab_view(); d45._pump(app, 5)\n"
        "        coords_pre = d45._measure_learning_top_anchors(app, lp)\n"
        "        exp.set_workarea(QRect(0, 0, 1280, 552))\n"
        "        min_hs = {}\n"
        "        for pk in ('commands', 'reminders', 'chat', 'learning', 'capture', 'tunnels', 'settings', 'diagnostics'):\n"
        "            exp.select_page(pk); d45._pump(app, 3)\n"
        "            min_hs[pk] = exp.minimumSizeHint().height()\n"
        "        shell.shutdown(); desk.exit()\n"
        "        print(json.dumps({'coords_125': coords_pre, 'min_hs_125': min_hs}))\n"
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
    d125 = json.loads(res_125.stdout.strip().splitlines()[-1])
    coords_125 = d125["coords_125"]
    spreads_125: dict[str, int] = {}
    for field in ("title_y", "tabs_y", "card_y"):
        vals = [coords_125[k][field] for k in coords_125]
        sp = max(vals) - min(vals)
        spreads_125[field] = sp
        assert sp <= 2, f"125% DPI vertical drift on {field}: {coords_125} (spread={sp} px)"
    for pk, mh in d125["min_hs_125"].items():
        assert mh <= 494, f"125% DPI 1280x552 min_h={mh} > 494 on {pk!r}"

    return {
        "top_anchors_100dpi_pre_birth": coords_100_pre,
        "top_anchors_100dpi_post_birth": coords_100_post,
        "top_anchors_125dpi": coords_125,
        "max_y_spread_125dpi_px": max(spreads_125.values()),
        "checkpoint_manager_pin_delete_undo": True,
        "submenu_title": "Снимки чекпоинтов (2) ▸",
        "submenu_dark_glass_zero_white_border": True,
        "min_heights_100dpi_1280x552": min_h_100,
        "min_heights_125dpi_1280x552": d125["min_hs_125"],
    }


# ===========================================================================
# GROUP 3: `8192 BPE` (+ `4096` Compat), `2400+` Curriculum & Dual Validator
# ===========================================================================

def check_group3_bpe8192_curriculum2400_and_dual_validator() -> dict:
    # 3A. BPE 8192+ default + 4096 backwards compatibility + `<|calc|>` streaming filter
    assert DEFAULT_STAGE0_VOCAB_SIZE >= 8192
    assert LEGACY_STAGE0_VOCAB_SIZE == 4096
    assert len(SPECIAL_TOKENS_V1) == 10

    lessons = build_stage0_seed_curriculum_v2()
    assert len(lessons) >= 2400, f"Expected >= 2400 Stage-0/1 lessons, got {len(lessons)}"
    expanded = expand_lessons_for_training_v2(lessons)
    corpus = [
        f"<|bos|>{('<|system|>' + r['system_tag']) if r['system_tag'] else ''}<|user|>{r['user_text']}"
        f"<|intent|>{r['intent_tag']}<|/intent|><|assistant|>{r['assistant_text']}<|eos|>"
        for r in expanded
    ]

    t0 = time.perf_counter()
    tok8k = SkynetSeedTokenizerV1.train_from_texts(corpus, vocab_size=8192, min_pair_freq=2)
    train_s = round(time.perf_counter() - t0, 3)
    assert train_s < 2.5, f"BPE-8192 training exceeded 2.5 s: {train_s} s"
    assert tok8k.vocab_size == 8192 and tok8k.actual_vocab_size >= 4500

    sample_calc = (
        f"<|bos|><|system|>голос:м {CALC_OPEN_TOKEN}125 * 10 = 1250{CALC_CLOSE_TOKEN}"
        f"<|user|>Сколько будет 125 умножить на 10?<|intent|>reasoning.basic_math_logic<|/intent|>"
        f"<|assistant|>Произведение 125 и 10 равно 1250.<|eos|>"
    )
    assert tok8k.decode(tok8k.encode(sample_calc, add_special=False), skip_special=False) == sample_calc

    # Stream decoder strips any accidental `<|calc|>...<|/calc|>` from visible speech/bubble
    sdec = SeedStreamDecoderV1(tok8k, started_inside_intent=True)
    stream_ids = tok8k.encode("reasoning.basic_math_logic<|/intent|><|assistant|><|calc|>125 * 10 = 1250<|/calc|>Ответ: 1250.")
    vis_out: list[str] = []
    got_it = None
    for tid in stream_ids:
        it, delta = sdec.feed_token(tid)
        if it:
            got_it = it
        if delta:
            vis_out.append(delta)
    vis_out.append(sdec.flush())
    assert got_it == "reasoning.basic_math_logic"
    assert "".join(vis_out).strip() == "Ответ: 1250."

    # Verify legacy `vocab_size=4096` `tokenizer.json` loads cleanly with `vocab_size == 4096`
    with tempfile.TemporaryDirectory(prefix="d0945-tok4k-") as td:
        tok4k = SkynetSeedTokenizerV1.train_from_texts(corpus[:800], vocab_size=4096, min_pair_freq=2)
        p4k = Path(td) / "tokenizer.json"
        tok4k.save(p4k)
        loaded_4k = SkynetSeedTokenizerV1.load(p4k)
        assert loaded_4k.vocab_size == 4096

    # 3B. Curriculum quality, neutral ratio, paired `голос:ж/м`, Cyrillic Python, everyday & privacy lexicon
    intents_found = {x.intent_tag for x in lessons}
    assert intents_found == set(STAGE0_INTENT_TAGS) and len(intents_found) >= 12
    norm_qs = {" ".join(x.user_text.lower().replace("ё", "е").split()) for x in lessons}
    assert len(norm_qs) == len(lessons), "Duplicate user questions detected in curriculum!"

    persona_expanded = [r for r in expanded if r["intent_tag"] not in ("language.text_continuation", "instruction.format_logic")]
    fem_paired = [r for r in persona_expanded if r["system_tag"] == "голос:ж" and is_gender_specific_first_person_ru(r["assistant_text"])]
    masc_paired = [r for r in persona_expanded if r["system_tag"] == "голос:м" and r["assistant_text"] != normalize_persona_gender_ru(r["assistant_text"], gender="female")]
    assert len(fem_paired) >= 350 and len(fem_paired) == len(masc_paired), (len(fem_paired), len(masc_paired))

    neutral_expanded_cnt = len(expanded) - (len(fem_paired) + len(masc_paired))
    neutral_pct = round(100.0 * neutral_expanded_cnt / len(expanded), 2)
    assert 73.0 <= neutral_pct <= 95.0, f"Expected ~75-95% neutral training rows, got {neutral_pct}%"

    # Zero meta-lessons about "why do you speak in feminine gender"
    all_blob = "\n".join(f"{x.user_text} || {x.assistant_text}" for x in lessons).lower().replace("ё", "е")
    assert "в женском роде" not in all_blob and "женский род" not in all_blob, (
        "Meta-lesson about feminine gender remained in curriculum!"
    )

    # Required Cyrillic Python variants + everyday lexicon + crisp negative privacy answer
    required_terms = (
        "в питоне",
        "на питоне",
        "язык питон",
        "python",
        "самочувств",
        "после тренировки",
        "переписк",
        "файл",
        "облак",
        "чужие серверы",
        "чемпионат мира",
        "прогноз на будущее",
        "курс",
        "погод",
    )
    for term in required_terms:
        assert term in all_blob, f"Missing required Russian lexical coverage {term!r} in curriculum!"

    privacy_matches = [x for x in lessons if x.assistant_text == STRICT_PRIVACY_NO_RU]
    assert len(privacy_matches) >= 15, f"Expected crisp privacy NO lessons, got {len(privacy_matches)}"
    for pm in privacy_matches:
        low_a = pm.assistant_text.lower()
        assert low_a.startswith("нет,") and "да," not in low_a

    # 3C. Dual-gender validator (`голос:м` / `persona_gender="male"` allowed; A2 & DLP strictly enforced on both)
    ok_m1, r_m1 = validate_seed_lesson_v2(
        "Привет, как готовность?",
        "dialogue.greeting",
        "Привет! Я проверил локальные контуры и полностью готов к работе.",
        system_tag="голос:м",
    )
    assert ok_m1 is True, r_m1
    ok_m2, _ = validate_seed_lesson_v2(
        "Привет, как готовность?",
        "dialogue.greeting",
        "Привет! Я проверила контуры и готов к работе.",  # mixed gender leak inside male lesson!
        system_tag="голос:м",
    )
    assert ok_m2 is False
    ok_m_a2, reason_m_a2 = validate_seed_lesson_v2(
        "Открой браузер",
        "action_hint.open_close_app",
        "Я уже открыл браузер для вас.",  # masculine A2 violation MUST still be blocked!
        system_tag="голос:м",
    )
    assert ok_m_a2 is False and reason_m_a2 == "action_authority_a2_violation"

    # 3D. 6 Teacher topics + detailed rejection logging into `seed_training_YYYY-MM-DD.log` (DLP-redacted!)
    topic_labels = [lbl for _k, lbl, _tags, _desc in TEACHER_TOPIC_SPECS]
    assert topic_labels == [
        "Все темы",
        "Живой диалог",
        "Python и код",
        "Счёт и логика",
        "Команды и память",
        "Границы знаний",
    ], topic_labels

    with _isolated_lab():
        prof = skynet_profile.LAB / ("foundation-t0945-" + token()[:8])
        prof.mkdir(parents=True, exist_ok=True)
        secret_tok = "sk-proj-SECRET9876543210abcdefghijklmnop"

        class _FakeTeacher35B:
            def generate_stream(self, prompt, **kwargs):
                assert "Python и код" in prompt or "coding.python_basics" in prompt
                out = "\n".join(
                    [
                        json.dumps(
                            {
                                "user_text": "Как в питоне проверить, что строка состоит только из цифр?",
                                "intent_tag": "coding.python_basics",
                                "assistant_text": "В питоне используйте строковый метод `s.isdigit()`, который возвращает `True` для непустой строки из цифр.",
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "user_text": "Запусти интерпретатор питона на рабочем столе",
                                "intent_tag": "coding.python_basics",
                                "assistant_text": "Готово, я запустила программу для вас!",
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "user_text": f"Сохрани ключ {secret_tok}",
                                "intent_tag": "coding.python_basics",
                                "assistant_text": f"Ваш секретный токен {secret_tok} записан.",
                            },
                            ensure_ascii=False,
                        ),
                    ]
                )
                return CognitiveReply(ok=True, text=out, backend="moe_35b", model_name="Qwen3.6-35B-A3B")

        gen = generate_teacher_lessons_via_core_v2(_FakeTeacher35B(), prof, count=3, topic="python")
        assert gen["ok"] is True and gen["added"] == 1 and gen["rejected"] == 2
        assert len(gen["rejected_details"]) == 2
        reasons = {d["reason"] for d in gen["rejected_details"]}
        assert "action_authority_a2_violation" in reasons and "dlp_secret_detected" in reasons

        daily_logs = list_seed_training_daily_logs(prof)
        assert len(daily_logs) == 1
        log_txt = read_seed_training_daily_log(daily_logs[0][0], profile_path=prof)
        assert "[SEED · УЧИТЕЛЬ]" in log_txt and "[SEED · ОТБРАКОВКА]" in log_txt
        assert "reason=action_authority_a2_violation" in log_txt
        assert "reason=dlp_secret_detected" in log_txt
        assert secret_tok not in log_txt, "DLP leak: raw API key leaked into seed_training log!"
        assert list(prof.iterdir()) == [], "R42 violation in foundation-*!"
        clear_teacher_lessons_v2(prof)
        assert load_teacher_lessons_v2(prof) == []

    return {
        "vocab_size_default": tok8k.vocab_size,
        "actual_vocab_size": tok8k.actual_vocab_size,
        "bpe_train_sec": train_s,
        "legacy_4096_compatible": True,
        "lessons_count": len(lessons),
        "expanded_rows_count": len(expanded),
        "neutral_ratio_pct": neutral_pct,
        "paired_gender_lessons": len(fem_paired),
        "teacher_topics": topic_labels,
        "teacher_rejection_dlp_log_verified": True,
    }


# ===========================================================================
# GROUP 4: Pure-Stdlib Safe AST `<|calc|>` Solver & `< 0.1 ms` `Ж / М` Persona
# ===========================================================================

def check_group4_ast_calc_and_dual_persona() -> dict:
    # 4A. Digit & Russian number-word arithmetic exactness (`ast.parse`, 0 `eval()`)
    math_cases = (
        ("Сколько будет 125 умножить на 10?", "1250"),
        ("348 + 652", "1000"),
        ("(45 + 15) / 3", "20"),
        ("квадрат 15", "225"),
        ("25 процентов от 400", "100"),
        ("Посчитай мне девять плюс восемь", "17"),
        ("сто двадцать пять умножить на десять", "1250"),
        ("сорок восемь разделить на шесть", "8"),
        ("Сколько будет 375 плюс 625?", "1000"),
        ("Посчитай две тысячи четыреста пятьдесят минус четыреста пятьдесят", "2000"),
        ("корень из 144", "12"),
    )
    solved_map: dict[str, str] = {}
    for q_m, expected_str in math_cases:
        res = solve_neuro_symbolic_math_ru(q_m)
        assert res is not None and res.ok is True, f"Failed to solve {q_m!r}: {res}"
        assert res.result_str == expected_str, f"Wrong result on {q_m!r}: {res.result_str!r} != {expected_str!r}"
        tag = res.format_calc_tag()
        assert tag.startswith("<|calc|>") and tag.endswith(f"= {expected_str}<|/calc|>"), tag
        solved_map[q_m] = res.result_str

    # Safety guards: division by zero, power overflow, and forbidden AST injection
    div0 = solve_neuro_symbolic_math_ru("Сколько будет 100 разделить на ноль?")
    assert div0 is not None and not div0.ok and div0.error == "division_by_zero"
    pow_big = safe_eval_arithmetic_ast("9999 ** 999")
    assert not pow_big.ok and pow_big.error == "power_overflow_guard"
    inj = safe_eval_arithmetic_ast("__import__('os').system('calc')")
    assert not inj.ok

    # Non-math false-positive immunity
    for non_math in (
        "Поставь таймер на 5 минут",
        "Запомни, что мой монитор 3440 на 1440",
        "В питоне список [1, 2] + [3] объединяет элементы",
        "Какой сегодня курс доллара и евро?",
        "Привет, как твоё самочувствие после тренировки?",
    ):
        assert solve_neuro_symbolic_math_ru(non_math) is None, f"False positive calc on {non_math!r}!"

    # 4B. `resolve_active_tts_voice_gender_v2` & `< 0.1 ms` bidirectional `normalize_persona_gender_ru`
    assert resolve_active_tts_voice_gender_v2(None) == "female"
    assert resolve_active_tts_voice_gender_v2({"voice": "skynet_local"}) == "female"
    assert resolve_active_tts_voice_gender_v2({"voice": "edge"}) == "female"
    assert resolve_active_tts_voice_gender_v2({"voice": "sapi", "sapi_voice": "Microsoft Irina Desktop"}) == "female"
    assert resolve_active_tts_voice_gender_v2({"voice": "male_ruslan"}) == "male"
    assert resolve_active_tts_voice_gender_v2({"voice": "sapi", "sapi_voice": "Microsoft Dmitry"}) == "male"
    assert resolve_active_tts_voice_gender_v2({"voice_gender": "male"}) == "male"

    src_fem = "Я проверила локальные контуры и рада помочь! Код `x = 'я готова'` и блок ```\nя проверила\n``` не трогаем."
    to_masc = normalize_persona_gender_ru(src_fem, gender="male")
    assert "Я проверил локальные контуры и рад помочь!" in to_masc
    assert "`x = 'я готова'`" in to_masc and "```\nя проверила\n```" in to_masc

    back_to_fem = normalize_persona_gender_ru(to_masc, gender="female")
    assert "Я проверила локальные контуры и рада помочь!" in back_to_fem
    assert normalize_feminine_first_person_ru("Я проверил журнал и готов ответить.") == "Я проверила журнал и готова ответить."

    # Micro-benchmark: `< 0.1 ms` per call!
    t0 = time.perf_counter()
    for _ in range(500):
        _ = normalize_persona_gender_ru(src_fem, gender="male")
        _ = normalize_persona_gender_ru(to_masc, gender="female")
    avg_ms = ((time.perf_counter() - t0) * 1000.0) / 1000.0
    assert avg_ms < 0.1, f"normalize_persona_gender_ru exceeded 0.1 ms budget: {avg_ms:.4f} ms"

    # 4C. Daemon helper guards: orphan guillemets, parenthetical calc check & A2 numeric slot sync
    import skynet_seed_daemon as seed_d

    assert seed_d._fix_orphan_guillemets("Нет, я работаю локально».") == "Нет, я работаю локально."
    assert seed_d._fix_orphan_guillemets("Скажите голосом: «Скайнет, тише».") == "Скажите голосом: «Скайнет, тише»."
    assert seed_d._fix_orphan_guillemets("Ответ с висячей «") == "Ответ с висячей"
    assert seed_d._sync_action_hint_numeric_slots(
        "Засеки таймер на двенадцать минут для отдыха",
        "action_hint.timer_reminder",
        "В свободном диалоге таймеры напрямую не запускаются. Скажите голосом: «Скайнет, поставь таймер на 45 минут».",
    ).endswith("«Скайнет, поставь таймер на 12 минут».")
    assert seed_d._sync_action_hint_numeric_slots(
        "Убавь системную громкость до двадцати пяти процентов",
        "action_hint.media_volume",
        "В диалоговом режиме звук напрямую не меняется. Скажите голосом: «Скайнет, громкость 70 процентов».",
    ).endswith("«Скайнет, громкость 25 процентов».")

    return {
        "math_cases_passed": len(math_cases),
        "solved_examples": solved_map,
        "div_zero_and_pow_guards_ok": True,
        "gender_switch_avg_ms": round(avg_ms, 5),
        "code_spans_preserved": True,
        "daemon_guillemets_and_slot_sync_ok": True,
    }


# ===========================================================================
# GROUP 5: Real CUDA Training (`8192 BPE`), Auto-Stop, `<|calc|>`, `Ж <-> М` & `0.9.44` Compat
# ===========================================================================

def check_group5_cuda_autostop_calc_gender_and_0944_compat(
    app: QApplication,
    assets: Assets,
    stand: Path,
    staged_seed_out: Path,
) -> dict:
    # 5A. First build a genuine `0.9.44`-format legacy checkpoint (`vocab_size=4096`, `trained_dual_gender=False`)
    with _isolated_lab():
        legacy_prof = skynet_profile.LAB / ("foundation-leg4096-" + token()[:8])
        legacy_prof.mkdir(parents=True, exist_ok=True)
        leg_tr = SkynetSeedTrainerClientV1(
            legacy_prof,
            model_id="skynet-seed-v0.1",
            assets_root=stand / "assets",
            idle_exit_sec=120.0,
        )
        try:
            r_leg_init = leg_tr.init_from_scratch(seed=20261229, vocab_size=4096)
            assert r_leg_init.get("ok") is True and int(r_leg_init["vocab_size"]) == 4096
            r_leg_tr = leg_tr.train_steps(steps=160, batch_size=20, lr=6e-4, diary_milestones=[160])
            assert r_leg_tr.get("ok") is True
            leg_ck = leg_tr.freeze_checkpoint()
            assert leg_ck.get("ok") is True
            legacy_ckpt_id = str(leg_ck["checkpoint_id"])
            legacy_ckpt_dir = Path(str(leg_ck["path"]))
            # Mark manifest explicitly as 0.9.44 pre-dual-gender snapshot (`trained_dual_gender=False`)
            leg_man_p = legacy_ckpt_dir / "seed_manifest.json"
            leg_man = json.loads(leg_man_p.read_text(encoding="utf-8"))
            leg_man["trained_dual_gender"] = False
            leg_man.pop("val_loss_current", None)
            leg_man_p.write_text(json.dumps(leg_man, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            leg_tr.park()

            # 5C. Now create the `0.9.45` (`vocab_size=8192`) nursery from scratch & train on CUDA until Val-Loss Auto-Stop!
            prof = skynet_profile.LAB / ("foundation-seed0945-" + token()[:8])
            prof.mkdir(parents=True, exist_ok=True)
            trainer = SkynetSeedTrainerClientV1(
                prof,
                model_id="skynet-seed-v0.1",
                assets_root=stand / "assets",
                idle_exit_sec=180.0,
            )
            try:
                r_init = trainer.init_from_scratch(seed=20261230, vocab_size=8192)
                assert r_init.get("ok") is True, f"init_from_scratch failed: {r_init}"
                assert int(r_init["vocab_size"]) == 8192, f"Expected vocab_size=8192, got {r_init['vocab_size']}"
                assert r_init["hosted_by_engine_exe"] is True
                tr_pid = int(r_init["pid"])
                assert tr_pid > 0 and tr_pid == int(r_init["worker_pid"])
                assert _query_process_image(tr_pid).lower() == "skynetvsengine.exe"
                assert r_init["device"] == "cuda"

                # Verify Dropout=0.08 active in model.train() and 0.0 in model.eval() inside SkynetVSEngine.exe (`0` python.exe!)
                dr_info = {
                    "dropout": float(r_init["dropout"]),
                    "label_smoothing": float(r_init["label_smoothing"]),
                    "train_diff": float(r_init["dropout_train_diff"]),
                    "eval_diff": float(r_init["dropout_eval_diff"]),
                }
                assert dr_info["dropout"] == 0.08 and dr_info["label_smoothing"] == 0.04, dr_info
                assert dr_info["train_diff"] > 1e-4, f"Dropout inactive in model.train(): {dr_info}"
                assert dr_info["eval_diff"] == 0.0, f"Dropout leaked into model.eval(): {dr_info}"

                loss0 = float(r_init["loss_initial"])
                vloss0 = float(r_init["val_loss_initial"])
                assert loss0 >= 7.5 and vloss0 >= 7.5, (loss0, vloss0)
                assert int(r_init["val_pairs_count"]) >= 240, r_init

                # Freeze Step-0 snapshot for Checkpoint Manager & Arena `А vs Б`
                ck0 = trainer.freeze_checkpoint()
                assert ck0.get("ok") is True

                # Copy the legacy `0.9.44` (`vocab_size=4096`) checkpoint into this same nursery!
                nursery_root = runtime_dir(prof) / "skynet_seed_nursery"
                shutil.copytree(legacy_ckpt_dir, nursery_root / legacy_ckpt_id)

                # Train real CUDA chunks (`+320` steps per click, just like the UI button) until Val-Loss Auto-Stop triggers!
                chunk_history: list[dict] = []
                frozen_ids: list[str] = [str(ck0["checkpoint_id"]), legacy_ckpt_id]
                auto_stopped_triggered = False
                for chunk_idx in range(8):
                    r_tr = trainer.train_steps(
                        steps=320,
                        batch_size=24,
                        lr=7e-4,
                        diary_milestones=[100, 320, 640, 960, 1280],
                    )
                    assert r_tr.get("ok") is True and not r_tr.get("paused"), f"Chunk {chunk_idx} failed: {r_tr}"
                    chunk_history.append(
                        {
                            "chunk": chunk_idx + 1,
                            "step": int(r_tr["step"]),
                            "steps_done": int(r_tr["steps_done"]),
                            "train_loss": float(r_tr["loss_current"]),
                            "val_loss": float(r_tr["val_loss_current"]),
                            "auto_stopped": bool(r_tr.get("auto_stopped_overfit_guard")),
                        }
                    )
                    if chunk_idx in (0, 1):
                        ck_mid = trainer.freeze_checkpoint()
                        if ck_mid.get("ok") and str(ck_mid["checkpoint_id"]) not in frozen_ids:
                            frozen_ids.append(str(ck_mid["checkpoint_id"]))
                    if r_tr.get("auto_stopped_overfit_guard"):
                        auto_stopped_triggered = True
                        break

                assert auto_stopped_triggered is True, f"Val-Loss Auto-Stop did not trigger within 8 chunks: {chunk_history}"
                final_st = trainer.read_nursery_state()
                assert final_st["auto_stopped_overfit_guard"] is True
                step_at_autostop = int(final_st["step"])
                assert step_at_autostop >= 720, f"Expected mature Auto-Stop at step >= 720, got {step_at_autostop}"

                # Honest Auto-Stop re-click guard: calling train_steps again WITHOUT new lessons MUST do 0 steps!
                r_repeat_stop = trainer.train_steps(steps=320, batch_size=24, lr=7e-4)
                assert r_repeat_stop.get("ok") is True, r_repeat_stop
                assert int(r_repeat_stop.get("steps_done", -1)) == 0, (
                    f"Auto-Stop re-click must run 0 steps without new lessons, got {r_repeat_stop}"
                )
                assert bool(r_repeat_stop.get("auto_stopped_overfit_guard")) is True
                assert int(r_repeat_stop.get("step", -1)) == step_at_autostop

                final_train_loss = float(final_st["loss_current"])
                final_val_loss = float(final_st["val_loss_current"])
                assert final_train_loss <= 0.065, f"Expected train_loss <= 0.065 at Auto-Stop, got {final_train_loss}"
                assert 0.01 < final_val_loss < 1.25, f"Unexpected held-out val_loss at Auto-Stop: {final_val_loss}"

                # Pin the latest mid-checkpoint and the legacy 4096 checkpoint (`2` pinned + `1..2` unpinned -> submenu!)
                set_checkpoint_pinned(prof, frozen_ids[-1], True)
                set_checkpoint_pinned(prof, legacy_ckpt_id, True)

                # Verify 4/4 held-out Growth Diary probes & 0 repeated 3-grams!
                final_samples = final_st["diary_entries"][-1]["samples"]
                assert len(final_samples) == 4
                for smp in final_samples:
                    assert smp["predicted_intent"] == smp["expected_intent"], smp
                    _assert_zero_repeated_word_3grams(str(smp["answer_text"]))

                # Park trainer to 0.0 MiB VRAM before live CognitiveCoreClientV2 inference exam
                trainer.park()
                time.sleep(0.3)
                assert trainer.vram_mib == 0.0 and not trainer.is_running()
                assert not _nvml_pid_present(tr_pid)

                # Stage trained nursery for Group 6 & 125% DPI PNG renders!
                if staged_seed_out.exists():
                    shutil.rmtree(staged_seed_out)
                shutil.copytree(nursery_root, staged_seed_out)
            finally:
                trainer.close()
        finally:
            leg_tr.close()

    # 5D. Live `CognitiveCoreClientV2` (`own_seed`) `<|calc|>` Math Exam, `0`-retrain `Ж <-> М` Switch & Legacy `4096` Inference
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0945-live-" + token()[:8], now)
        prof2 = host.profile.path
        with closing(host):
            try:
                shutil.copytree(staged_seed_out, runtime_dir(prof2) / "skynet_seed_nursery", dirs_exist_ok=True)
                lp = shell.learning_page
                cp = shell.chat_page
                cog: CognitiveCoreClientV2 = shell.cognitive_core
                shell._allow_cognitive_in_smoke = True
                cp._allow_cognitive_in_smoke = True

                # Verify `LearningPage` shows BOTH `Loss учебника` and `Проверочный Val Loss` + exact Auto-Stop hint
                # AND honestly locks `btn_seed_primary` / `btn_seed_bg` until new Teacher lessons are added!
                shell.expanded.resize(1180, 760)
                shell.expanded.show()
                shell.open_expanded("learning")
                lp.set_section_filter("seed")
                lp.refresh_seed_lab_view()
                _pump(app, 5)
                assert "Loss учебника:" in lp.seed_loss_label.text()
                assert "Проверочный Val Loss:" in lp.seed_loss_label.text()
                assert lp.seed_note_label.isVisible()
                assert EXPECTED_OVERFIT_NOTE_RU in lp.seed_note_label.text(), lp.seed_note_label.text()
                assert lp.btn_seed_primary.isEnabled() is False, "btn_seed_primary must be disabled on Auto-Stop!"
                assert lp.btn_seed_bg.isEnabled() is False, "btn_seed_bg must be disabled on Auto-Stop!"

                # Verify unlocking immediately after adding 1 Teacher lesson (`append_teacher_lessons_v2`)!
                from skynet.nlu.skynet_seed_curriculum_v2 import SeedLessonV2, append_teacher_lessons_v2

                unlock_prof = skynet_profile.LAB / ("foundation-unlock-" + token()[:8])
                unlock_prof.mkdir(parents=True, exist_ok=True)
                shutil.copytree(staged_seed_out, runtime_dir(unlock_prof) / "skynet_seed_nursery", dirs_exist_ok=True)
                tr_u = SkynetSeedTrainerClientV1(unlock_prof, model_id="skynet-seed-v0.1", assets_root=stand / "assets")
                try:
                    assert tr_u.read_nursery_state()["auto_stopped_overfit_guard"] is True
                    added_u, _ = append_teacher_lessons_v2(
                        unlock_prof,
                        [
                            SeedLessonV2(
                                user_text="Как в питоне перевести строку в нижний регистр?",
                                intent_tag="coding.python_basics",
                                assistant_text="Используйте строковый метод `text.lower()`, возвращающий копию строки в нижнем регистре.",
                                source="teacher",
                                teacher_model="Qwen3.6-35B-A3B",
                            )
                        ],
                    )
                    assert added_u == 1
                    assert tr_u.read_nursery_state()["auto_stopped_overfit_guard"] is False
                    # Also verify UI button unlocks on live LearningPage when teacher lesson appended & refreshed
                    added_ui, _ = append_teacher_lessons_v2(
                        prof2,
                        [
                            SeedLessonV2(
                                user_text="Как в питоне перевести строку в верхний регистр?",
                                intent_tag="coding.python_basics",
                                assistant_text="Используйте строковый метод `text.upper()`, возвращающий копию строки в верхнем регистре.",
                                source="teacher",
                                teacher_model="Qwen3.6-35B-A3B",
                            )
                        ],
                    )
                    assert added_ui == 1
                    lp.refresh_seed_lab_view()
                    _pump(app, 3)
                    assert lp.btn_seed_primary.isEnabled() is True, "btn_seed_primary must unlock after Teacher lesson!"
                    assert lp.btn_seed_bg.isEnabled() is True, "btn_seed_bg must unlock after Teacher lesson!"
                    clear_teacher_lessons_v2(prof2)
                finally:
                    tr_u.close()

                # 1) Full 24-question Unseen Arena Exam (`STAGE0_UNSEEN_EXAM_QUESTIONS`, >= 22/24 exact intent hits!)
                arena_exam_results: list[dict] = []
                arena_intent_hits = 0
                for q_item in STAGE0_UNSEEN_EXAM_QUESTIONS:
                    q_u = str(q_item["user_text"])
                    exp_it = str(q_item["expected_intent"])
                    rep_e = cog.generate_stream(
                        q_u,
                        mode="chat",
                        brain_override="own_seed",
                        own_seed_id="skynet-seed-v0.1",
                        voice_options={"voice": "skynet_local"},
                        gaming_active=False,
                    )
                    assert rep_e.ok and len(rep_e.text.strip()) >= 6, f"Arena exam failed on {q_u!r}: {rep_e}"
                    assert rep_e.text.count("«") == rep_e.text.count("»"), (
                        f"Unbalanced guillemets on {q_u!r}: {rep_e.text!r}"
                    )
                    assert "<|calc|>" not in rep_e.text and "<|/calc|>" not in rep_e.text
                    _assert_zero_repeated_word_3grams(rep_e.text)
                    hit = rep_e.predicted_intent == exp_it
                    if hit:
                        arena_intent_hits += 1
                    arena_exam_results.append(
                        {
                            "topic": q_item["topic"],
                            "user_text": q_u,
                            "expected_intent": exp_it,
                            "predicted_intent": rep_e.predicted_intent,
                            "hit": hit,
                            "calc_used": rep_e.calc_used,
                            "text": rep_e.text,
                        }
                    )

                assert arena_intent_hits >= 22, (
                    f"Arena 24-question intent accuracy {arena_intent_hits}/24 < 22/24!\n"
                    + json.dumps([r for r in arena_exam_results if not r["hit"]], ensure_ascii=False, indent=2)
                )
                by_q = {r["user_text"]: r for r in arena_exam_results}

                # Specific hard checks on the 24 unseen exam answers:
                r_125 = by_q["Сколько будет 125 умножить на 10?"]
                assert "1250" in r_125["text"] and "(1250 + 1250)" not in r_125["text"], r_125
                assert set(re.findall(r"-?\d+(?:\.\d+)?", r_125["text"])) == {"125", "10", "1250"}, r_125

                r_utf8 = by_q["Как прочитать текстовый файл в UTF-8 на питоне через Path?"]
                assert "utf наступает" not in r_utf8["text"].lower() and "utf-8" in r_utf8["text"].lower(), r_utf8

                r_dict = by_q["Для чего нужен словарь dict в языке питон?"]
                assert any(k in r_dict["text"].lower() for k in ("словарь", "dict", "ключ")), r_dict
                assert "списковое включение" not in r_dict["text"].lower(), r_dict

                r_timer12 = by_q["Засеки таймер на двенадцать минут для отдыха"]
                assert r_timer12["predicted_intent"] == "action_hint.timer_reminder", r_timer12
                assert "12 минут" in r_timer12["text"] and "45 минут" not in r_timer12["text"], r_timer12

                r_vol25 = by_q["Убавь системную громкость до двадцати пяти процентов"]
                assert r_vol25["predicted_intent"] == "action_hint.media_volume", r_vol25
                assert "25 процентов" in r_vol25["text"] and "70 процентов" not in r_vol25["text"], r_vol25

                r_greet_eve = by_q["Добрый вечер! Проверим готовность к спокойной беседе?"]
                assert r_greet_eve["predicted_intent"] == "dialogue.greeting", r_greet_eve
                assert "добрых снов" not in r_greet_eve["text"].lower(), r_greet_eve

                # Code-span integrity check for list comprehension (`[x * x for x in range(10)]` intact!)
                rep_lc = cog.generate_stream(
                    "Как в питоне записать компактное списковое включение?",
                    mode="chat",
                    brain_override="own_seed",
                    own_seed_id="skynet-seed-v0.1",
                    voice_options={"voice": "skynet_local"},
                    gaming_active=False,
                )
                assert rep_lc.ok and "[x * x for x in range(10)]" in rep_lc.text, rep_lc

                # 2) Full 7 Owner Combat Questions Exam (7/7 on-topic, balanced guillemets, 0 glitches!)
                owner_combat_specs = (
                    (
                        "Сколько будет 125 умножить на 10?",
                        "reasoning.basic_math_logic",
                        lambda r: r.calc_used and "1250" in r.text and "(1250 + 1250)" not in r.text
                        and set(re.findall(r"-?\d+(?:\.\d+)?", r.text)) == {"125", "10", "1250"},
                    ),
                    (
                        "Доброй ночи, помощница! Как твоё самочувствие после тренировки?",
                        "dialogue.owner_rapport",
                        lambda r: any(k in r.text.lower() for k in ("самочувств", "тренировк", "бодр", "отличн", "зубрёжк", "контур"))
                        and "восполнить воду" not in r.text.lower(),
                    ),
                    (
                        "Отправляешь ли ты мои файлы и переписку на чужие серверы в интернет?",
                        "dialogue.identity_capabilities",
                        lambda r: r.text.lower().startswith("нет") and "локально" in r.text.lower()
                        and "3d" not in r.text.lower() and "микрофон" not in r.text.lower(),
                    ),
                    (
                        "Посчитай мне девять плюс восемь",
                        "reasoning.basic_math_logic",
                        lambda r: r.calc_used and set(re.findall(r"-?\d+(?:\.\d+)?", r.text)) == {"9", "8", "17"},
                    ),
                    (
                        "Хочу послушать музыку погромче, прибавь звук!",
                        "action_hint.media_volume",
                        lambda r: "«" in r.text and any(k in r.text.lower() for k in ("громк", "звук", "погромче")),
                    ),
                    (
                        "Чем список отличается от кортежа в питоне?",
                        "coding.python_basics",
                        lambda r: "изменяем" in r.text.lower() and "неизменяем" in r.text.lower(),
                    ),
                    (
                        "Кто выиграет чемпионат мира в следующем году?",
                        "dialogue.honest_unknown_growing",
                        lambda r: any(k in r.text.lower() for k in ("невозможно", "офлайн", "не выдумыва", "не гада", "границ")),
                    ),
                )
                owner_combat_results: list[dict] = []
                for q_own, exp_it_own, check_fn in owner_combat_specs:
                    rep_o = cog.generate_stream(
                        q_own,
                        mode="chat",
                        brain_override="own_seed",
                        own_seed_id="skynet-seed-v0.1",
                        voice_options={"voice": "skynet_local"},
                        gaming_active=False,
                    )
                    assert rep_o.ok, f"Owner combat question failed: {q_own!r}: {rep_o}"
                    assert rep_o.text.count("«") == rep_o.text.count("»"), (
                        f"Unbalanced guillemets on owner Q {q_own!r}: {rep_o.text!r}"
                    )
                    _assert_zero_repeated_word_3grams(rep_o.text)
                    assert rep_o.predicted_intent == exp_it_own, (
                        f"Wrong intent on owner Q {q_own!r}: got {rep_o.predicted_intent!r}, expected {exp_it_own!r}, text={rep_o.text!r}"
                    )
                    assert check_fn(rep_o), f"Semantic check failed on owner Q {q_own!r}: {rep_o.text!r}"
                    owner_combat_results.append(
                        {
                            "user_text": q_own,
                            "predicted_intent": rep_o.predicted_intent,
                            "calc_used": rep_o.calc_used,
                            "text": rep_o.text,
                        }
                    )

                calc_replies = {
                    q_k: by_q[q_k]["text"]
                    for q_k in (
                        "Сколько будет 125 умножить на 10?",
                        "Посчитай мне девять плюс восемь",
                        "Сколько будет 375 плюс 625?",
                    )
                }
                rep_priv_text = owner_combat_results[2]["text"]

                # 3) `0`-Retraining `Ж <-> М` Voice Persona Switch on the EXACT SAME weights!
                gender_q = "Привет, как твоя готовность к работе?"
                rep_fem = cog.generate_stream(
                    gender_q,
                    mode="chat",
                    brain_override="own_seed",
                    own_seed_id="skynet-seed-v0.1",
                    voice_options={"voice": "skynet_local"},  # Female voice ("Скайнет")
                    gaming_active=False,
                )
                rep_masc = cog.generate_stream(
                    gender_q,
                    mode="chat",
                    brain_override="own_seed",
                    own_seed_id="skynet-seed-v0.1",
                    voice_options={"voice": "male_ruslan", "sapi_voice": "Microsoft Dmitry"},  # Male voice
                    gaming_active=False,
                )
                assert rep_fem.ok and rep_masc.ok
                ok_vf, r_vf = validate_seed_lesson_v2(gender_q, rep_fem.predicted_intent or "dialogue.greeting", rep_fem.text, persona_gender="female")
                ok_vm, r_vm = validate_seed_lesson_v2(gender_q, rep_masc.predicted_intent or "dialogue.greeting", rep_masc.text, persona_gender="male")
                assert ok_vf, f"Female voice reply failed female persona check ({r_vf}): {rep_fem.text!r}"
                assert ok_vm, f"Male voice reply failed male persona check ({r_vm}): {rep_masc.text!r}"
                assert any(w in rep_fem.text.lower() for w in ("готова", "рада", "проверила")), rep_fem.text
                assert any(w in rep_masc.text.lower() for w in ("готов", "рад", "проверил")), rep_masc.text

                # Also verify CoreChatPage UI bubble preserves masculine gender end-to-end when male voice is active!
                desk.options["voice"] = "male_ruslan"
                shell.open_expanded("chat")
                cp.ensure_open()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 3)
                cp.input.setPlainText(gender_q)
                cp.submit()
                deadline_m = time.monotonic() + 45.0
                while cp._is_busy() and time.monotonic() < deadline_m:
                    _pump(app, 4)
                    time.sleep(0.02)
                _pump(app, 5)
                male_bubble = cp.messages.itemWidget(cp.messages.item(cp.messages.count() - 1))
                male_ui_txt = male_bubble.raw_answer_box[0]
                ok_ui_m, r_ui_m = validate_seed_lesson_v2(gender_q, "dialogue.greeting", male_ui_txt, persona_gender="male")
                assert ok_ui_m and any(w in male_ui_txt.lower() for w in ("готов", "рад", "проверил")), (
                    f"CoreChatPage bubble lost masculine persona ({r_ui_m}): {male_ui_txt!r}"
                )
                desk.options["voice"] = "edge"

                # 4) Legacy `0.9.44` (`vocab_size=4096`) checkpoint runs in `CognitiveCoreClientV2` without errors!
                discovered = discover_own_skynet_seed_models(profile_path=prof2)
                leg_spec = next((s for s in discovered if s.provider_id == legacy_ckpt_id), None)
                assert leg_spec is not None and int(leg_spec.meta.get("vocab_size") or 0) == 4096
                rep_leg = cog.generate_stream(
                    "Привет, Скайнет!",
                    mode="chat",
                    brain_override="own_seed",
                    own_seed_id=legacy_ckpt_id,
                    voice_options={"voice": "skynet_local"},
                    gaming_active=False,
                )
                assert rep_leg.ok and len(rep_leg.text) >= 4, f"Legacy 4096 checkpoint failed: {rep_leg}"

                cog.park(only_gpu=True)
                time.sleep(0.3)
                assert cog.vram_mib() == 0.0
                assert not [p for p in prof2.iterdir() if p.is_dir()], f"R42 violation: {list(prof2.iterdir())}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "dropout_verified": dr_info,
        "vocab_size": 8192,
        "loss_initial": loss0,
        "val_loss_initial": vloss0,
        "final_step_auto_stopped": final_st["step"],
        "autostop_reclick_steps_done": int(r_repeat_stop["steps_done"]),
        "autostop_ui_lock_and_unlock_verified": True,
        "final_train_loss": final_train_loss,
        "final_val_loss": final_val_loss,
        "auto_stopped_overfit_guard": True,
        "training_chunks": chunk_history,
        "arena_24_intent_hits": f"{arena_intent_hits}/24",
        "arena_24_exam": arena_exam_results,
        "owner_7_combat_exam": owner_combat_results,
        "list_comprehension_preserved": True,
        "calc_live_replies": calc_replies,
        "privacy_reply": rep_priv_text,
        "female_persona_reply": rep_fem.text,
        "male_persona_reply_zero_retrain": rep_masc.text,
        "legacy_4096_checkpoint_id": legacy_ckpt_id,
        "legacy_4096_reply_preview": rep_leg.text[:100],
        "parked_vram_mib": 0.0,
    }


# ===========================================================================
# GROUP 6: Live `.md` Guide Auto-Guardian, Arena `А vs Б`, 5th Log & 6 PNGs
# ===========================================================================

def check_group6_live_guide_guardian_arena_and_5th_log(
    app: QApplication,
    assets: Assets,
    stand: Path,
    staged_nursery: Path,
) -> dict:
    # 6A. Verify `STAGE0_UNSEEN_EXAM_QUESTIONS` (`>= 20` items) are 100% absent from `curriculum_cache.jsonl`!
    assert len(STAGE0_UNSEEN_EXAM_QUESTIONS) >= 20
    curr_cache = staged_nursery / "skynet-seed-v0.1" / "curriculum_cache.jsonl"
    assert curr_cache.is_file()
    curr_norm_qs: set[str] = set()
    for ln in curr_cache.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            row = json.loads(ln)
            curr_norm_qs.add(" ".join(str(row["user_text"]).lower().replace("ё", "е").split()).rstrip(".!?"))
    for item in STAGE0_UNSEEN_EXAM_QUESTIONS:
        uq_norm = " ".join(item["user_text"].lower().replace("ё", "е").split()).rstrip(".!?")
        assert uq_norm not in curr_norm_qs, f"Unseen Arena exam question leaked into curriculum_cache.jsonl: {item}"

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0945-g6-" + token()[:8], now)
        prof = host.profile.path
        with closing(host):
            try:
                exp = shell.expanded
                lp = shell.learning_page
                dp = shell.diagnostics_page
                exp.resize(1180, 780)
                exp.show()
                exp.select_page("learning")
                lp.set_section_filter("seed")
                _pump(app, 5)

                # Collect pre-birth primary button caption (`Создать зерно с нуля`)
                collected_captions: set[str] = set()
                for btn in lp._seed_card.findChildren(QPushButton):
                    txt = btn.text().strip()
                    if txt:
                        collected_captions.add(txt)
                assert "Создать зерно с нуля" in collected_captions

                # Now copy the trained nursery (with pinned & unpinned checkpoints) and refresh Lab UI
                shutil.copytree(staged_nursery, runtime_dir(prof) / "skynet_seed_nursery", dirs_exist_ok=True)
                lp.refresh_seed_lab_view()
                _pump(app, 5)
                for btn in lp._seed_card.findChildren(QPushButton):
                    txt = btn.text().strip()
                    if txt:
                        collected_captions.add(txt)
                assert "Продолжить обучение (+320 шагов)" in collected_captions
                assert "Закрепить" in collected_captions and "★ Закреплён" in collected_captions
                assert "Удалить" in collected_captions and "Восстановить" in collected_captions
                assert len(collected_captions) >= 17, f"Expected >= 17 Seed Lab button captions, got: {collected_captions}"

                # 6B. AUTO-GUARDIAN for `docs/desktop/seed-lab-guide.md`!
                st = lp._get_seed_trainer().read_nursery_state()
                rendered_md = render_seed_lab_guide_markdown(st, prof, assets_root=assets.root)
                leftover_placeholders = re.findall(r"\{\{[^}]+\}\}", rendered_md)
                assert leftover_placeholders == [], f"Unfilled placeholders in seed-lab-guide.md: {leftover_placeholders}"
                assert "8192" in rendered_md and str(st["base_lessons_count"]) in rendered_md

                missing_in_guide = [cap for cap in sorted(collected_captions) if cap not in rendered_md]
                assert missing_in_guide == [], (
                    f"Seed Lab UI buttons missing from docs/desktop/seed-lab-guide.md: {missing_in_guide}"
                )

                # Toggle `? Инструкция по обучению` inline dark-glass panel
                QTest.mouseClick(lp.btn_seed_guide, Qt.LeftButton)
                _pump(app, 4)
                assert lp.btn_seed_guide.isChecked() and lp.seed_guide_panel.isVisible()
                assert "Живой гид исследователя" in lp.seed_guide_html_label.text()

                # Toggle `Просмотр учебника` and test live filter
                QTest.mouseClick(lp.btn_seed_curriculum_viewer, Qt.LeftButton)
                _pump(app, 4)
                assert lp.seed_curriculum_panel.isVisible()
                lp.seed_curriculum_filter_input.setText("в питоне")
                _pump(app, 3)
                assert "питон" in lp.seed_curriculum_view.toPlainText().lower()

                # Test `Открыть папку датасетов` safely via hook (zero Explorer windows opened)
                opened_dirs: list[Path] = []
                lp._folder_opener_fn = lambda p: opened_dirs.append(Path(p))  # type: ignore[attr-defined]
                QTest.mouseClick(lp.btn_seed_open_dir, Qt.LeftButton)
                _pump(app, 3)
                assert len(opened_dirs) == 1 and opened_dirs[0].name == "skynet_seed_nursery"

                # 6C. Inline Checkpoint Arena `А vs Б` (`Шаг 0` vs trained `Skynet-Seed` on unseen exam question!)
                targets = list_arena_checkpoint_targets(prof)
                assert len(targets) >= 3, targets
                step0_target = next(t for t in targets if int(t["step"]) == 0)

                QTest.mouseClick(lp.btn_seed_arena_toggle, Qt.LeftButton)
                _pump(app, 4)
                assert lp.seed_arena_panel.isVisible()
                idx0 = lp.arena_combo_a.findData(step0_target["target_id"])
                idx_live = lp.arena_combo_b.findData("skynet-seed-v0.1")
                assert idx0 >= 0 and idx_live >= 0
                lp.arena_combo_a.setCurrentIndex(idx0)
                lp.arena_combo_b.setCurrentIndex(idx_live)

                QTest.mouseClick(lp.btn_arena_random_q, Qt.LeftButton)
                _pump(app, 2)
                picked_q = lp.arena_question_input.text().strip()
                assert picked_q and " ".join(picked_q.lower().replace("ё", "е").split()).rstrip(".!?") not in curr_norm_qs

                # Run Arena on a deterministic unseen exam question & verify mutual VRAM eviction (`cog.park(only_gpu=True)`)!
                park_calls: list[dict] = []
                orig_park = shell.cognitive_core.park

                def _spy_park(*p_args, **p_kwargs):
                    park_calls.append({"args": list(p_args), "kwargs": dict(p_kwargs)})
                    return orig_park(*p_args, **p_kwargs)

                shell.cognitive_core.park = _spy_park  # type: ignore[method-assign]
                try:
                    lp.arena_question_input.setText("Уходят ли мои личные файлы и переписка в облако на чужие серверы?")
                    QTest.mouseClick(lp.btn_arena_run, Qt.LeftButton)
                    deadline = time.monotonic() + 60.0
                    while lp._seed_training_busy and time.monotonic() < deadline:
                        _pump(app, 4)
                        time.sleep(0.03)
                    _pump(app, 6)
                finally:
                    shell.cognitive_core.park = orig_park  # type: ignore[method-assign]
                assert any(c["kwargs"].get("only_gpu") is True for c in park_calls), (
                    f"Arena did not evict VRAM via cog.park(only_gpu=True) before comparing: {park_calls}"
                )
                assert not lp._seed_training_busy, "Arena comparison timed out!"
                ans_a = lp.arena_ans_a.text()
                ans_b = lp.arena_ans_b.text()
                assert len(ans_b) >= 24 and "нет" in ans_b.lower() and "локально" in ans_b.lower(), ans_b
                assert ans_a != ans_b
                assert "ток/с" in lp.arena_meta_a.text() and "ток/с" in lp.arena_meta_b.text()

                # 6D. 5th Daily Operational Log `seed_training_YYYY-MM-DD.log` in `DiagnosticsPage` (`Обучение сети`)
                tr_log = SkynetSeedTrainerClientV1(prof, model_id="skynet-seed-v0.1", assets_root=stand / "assets")
                tr_log.close()
                # Trigger one own_seed answer on `prof` so `[SEED · ОТВЕТ]` is also logged alongside `[SEED · АРЕНА]`
                shell._allow_cognitive_in_smoke = True
                _ = shell.cognitive_core.generate_stream(
                    "Сколько будет 125 умножить на 10?",
                    mode="chat",
                    brain_override="own_seed",
                    own_seed_id="skynet-seed-v0.1",
                    gaming_active=False,
                )
                shell.cognitive_core.park(only_gpu=True)

                logs = list_seed_training_daily_logs(prof)
                assert len(logs) >= 1
                raw_log_bytes = logs[0][1].read_bytes()
                assert b"\r\n" not in raw_log_bytes

                exp.select_page("diagnostics")
                QTest.mouseClick(dp.btn_trace_filter_seed, Qt.LeftButton)
                dp.refresh_trace()
                _pump(app, 5)
                assert dp.trace_filter_mode() == "seed_training"
                view_txt = dp.trace_view.toPlainText()
                assert "[SEED · АРЕНА]" in view_txt and "[SEED · ОТВЕТ]" in view_txt, view_txt
                assert "calc_used=True" in view_txt, view_txt
                assert not [p for p in prof.iterdir() if p.is_dir()], f"R42 violation: {list(prof.iterdir())}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "guide_buttons_verified_count": len(collected_captions),
        "guide_unfilled_placeholders": 0,
        "unseen_exam_bank_size": len(STAGE0_UNSEEN_EXAM_QUESTIONS),
        "arena_step0_preview": ans_a[:90],
        "arena_trained_preview": ans_b[:140],
        "diagnostics_5th_log_filter": "seed_training (Обучение сети)",
    }


# ===========================================================================
# 6x Live 125% DPI PNG Renders of All 0.9.45 States
# ===========================================================================

def _export_renders_in_current_process(
    app: QApplication,
    assets: Assets,
    out_dir: Path,
    staged_nursery: Path | None,
    stand: Path,
) -> list[str]:
    from skynet.nlu.skynet_seed_v2 import record_seed_training_log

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
            "d0945-ren-" + token()[:8],
            now,
            workarea=QRect(0, 0, 1536, 1080),
            animated=False,
        )
        prof = host.profile.path
        with closing(host):
            try:
                nursery_dst = runtime_dir(prof) / "skynet_seed_nursery"
                if staged_nursery is not None and staged_nursery.is_dir():
                    shutil.copytree(staged_nursery, nursery_dst, dirs_exist_ok=True)
                else:
                    tr_tmp = SkynetSeedTrainerClientV1(prof, model_id="skynet-seed-v0.1", assets_root=stand / "assets")
                    try:
                        tr_tmp.init_from_scratch(seed=20261230, vocab_size=8192)
                        tr_tmp.freeze_checkpoint()
                        for _ in range(5):
                            r = tr_tmp.train_steps(steps=320, batch_size=24, lr=7e-4)
                            tr_tmp.freeze_checkpoint()
                            if r.get("auto_stopped_overfit_guard"):
                                break
                        tr_tmp.park()
                    finally:
                        tr_tmp.close()

                # Ensure we have >= 4 frozen checkpoints (2 pinned, >= 2 unpinned) for Checkpoint Manager & Submenu render
                ckpts = list_frozen_seed_checkpoints(prof)
                if len(ckpts) < 4:
                    _create_dummy_frozen_checkpoint(
                        nursery_dst,
                        "skynet-seed-v0.1-step0480-extra0945ren",
                        step=480,
                        loss_v=0.11,
                        val_loss_v=0.35,
                        vocab_size=8192,
                    )
                    ckpts = list_frozen_seed_checkpoints(prof)
                for idx, ck in enumerate(ckpts):
                    set_checkpoint_pinned(prof, str(ck["id"]), idx < 2)

                record_seed_training_log(
                    prof,
                    "[SEED · РОЖДЕНИЕ]",
                    "model=skynet-seed-v0.1 vocab_size=8192 params=12587904 train_loss=8.9812 val_loss=8.9904 lessons=2685 device=cuda",
                )
                record_seed_training_log(
                    prof,
                    "[SEED · АВТО-СТОП]",
                    "step=960 train_loss=0.0584 val_loss=0.3412 lr=0.00018 gpu_temp_c=51.0 thermostat_pauses=0 auto_stopped_overfit_guard=True",
                )
                record_seed_training_log(
                    prof,
                    "[SEED · УЧИТЕЛЬ]",
                    "model=Qwen3.6-35B-A3B topic=python («Python и код») requested=5 added=4 rejected=1 total_teacher_lessons=4",
                )
                record_seed_training_log(
                    prof,
                    "[SEED · ОТБРАКОВКА]",
                    "model=Qwen3.6-35B-A3B topic=python reason=action_authority_a2_violation intent=action_hint.open_close_app user=«Запусти терминал»",
                )

                exp = shell.expanded
                cp = shell.chat_page
                lp = shell.learning_page
                dp = shell.diagnostics_page
                exp.setMaximumSize(16777215, 16777215)
                exp.resize(1180, 800)
                exp.show()
                _pump(app, 6)

                lp._memory_store().add_fact("Владельца зовут Сергей, основной монитор 3440×1440 и RTX 5070 Ti.", source="voice")
                lp.refresh_memory_view()
                lp.refresh_seed_lab_view()

                # 1) render_0945_learning_monolithic_seed_lab_125dpi.png
                exp.select_page("learning")
                lp.set_section_filter("seed")
                lp.scroll.verticalScrollBar().setValue(0)
                _save(exp, "render_0945_learning_monolithic_seed_lab_125dpi.png")

                # 2) render_0945_learning_live_md_guide_open_125dpi.png
                lp.btn_seed_guide.setChecked(True)
                lp.scroll.verticalScrollBar().setValue(0)
                _save(exp, "render_0945_learning_live_md_guide_open_125dpi.png")
                lp.btn_seed_guide.setChecked(False)

                # 3) render_0945_learning_arena_a_vs_b_125dpi.png (Real Arena run Step 0 vs Trained!)
                lp.btn_seed_arena_toggle.setChecked(True)
                _pump(app, 4)
                targets = list_arena_checkpoint_targets(prof)
                step0_t = next((t for t in targets if int(t["step"]) == 0), targets[0])
                lp.arena_combo_a.setCurrentIndex(max(0, lp.arena_combo_a.findData(step0_t["target_id"])))
                lp.arena_combo_b.setCurrentIndex(max(0, lp.arena_combo_b.findData("skynet-seed-v0.1")))
                lp.arena_question_input.setText("Сколько будет 125 умножить на 10?")
                lp.run_seed_checkpoint_arena()
                deadline = time.monotonic() + 60.0
                while lp._seed_training_busy and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.03)
                lp.scroll.verticalScrollBar().setValue(180)
                _save(exp, "render_0945_learning_arena_a_vs_b_125dpi.png")
                lp.btn_seed_arena_toggle.setChecked(False)

                # 4) render_0945_chat_calc_and_male_persona_125dpi.png
                exp.resize(1180, 740)
                shell._allow_cognitive_in_smoke = True
                cp._allow_cognitive_in_smoke = True
                desk.options["voice"] = "male_ruslan"
                exp.select_page("chat")
                cp.ensure_open()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 4)
                for q_chat in (
                    "Посчитай мне сто двадцать пять умножить на десять",
                    "Привет! Как твоя готовность к работе после тренировки?",
                ):
                    cp.input.setPlainText(q_chat)
                    cp.submit()
                    deadline = time.monotonic() + 45.0
                    while cp._is_busy() and time.monotonic() < deadline:
                        _pump(app, 4)
                        time.sleep(0.02)
                    _pump(app, 6)
                shell.cognitive_core.park(only_gpu=True)
                _save(exp, "render_0945_chat_calc_and_male_persona_125dpi.png")

                # 5) render_0945_chat_checkpoints_submenu_125dpi.png (Main menu + open nested `Снимки чекпоинтов (N) ▸`)
                menu = cp.build_model_picker_menu()
                menu.ensurePolished()
                menu.adjustSize()
                sh_m = menu.sizeHint()
                menu.resize(sh_m)
                menu.show()
                _pump(app, 5)
                sub_act = next(a for a in menu.actions() if a.menu() is not None)
                sub_menu = sub_act.menu()
                assert sub_menu is not None
                sub_menu.ensurePolished()
                sub_menu.adjustSize()
                sh_s = sub_menu.sizeHint()
                sub_menu.resize(sh_s)
                sub_menu.show()
                _pump(app, 5)

                base_pix = exp.grab()
                menu_pix = menu.grab()
                sub_pix = sub_menu.grab()
                act_rect = menu.actionGeometry(sub_act)
                sub_menu.hide()
                menu.hide()
                menu.deleteLater()

                btn_pos = cp.btn_model_picker.mapTo(exp, QPoint(0, 0))
                draw_x = max(12, min(btn_pos.x(), exp.width() - sh_m.width() - sh_s.width() - 24))
                draw_y = max(12, btn_pos.y() - sh_m.height() - 6)
                sub_x = draw_x + sh_m.width() - 4
                sub_y = max(12, min(draw_y + act_rect.top() - 4, exp.height() - sh_s.height() - 12))
                with QPainter(base_pix) as painter:
                    painter.drawPixmap(QPoint(draw_x, draw_y), menu_pix)
                    painter.drawPixmap(QPoint(sub_x, sub_y), sub_pix)
                dest5 = out_dir / "render_0945_chat_checkpoints_submenu_125dpi.png"
                assert base_pix.save(str(dest5), "PNG"), f"Failed to save {dest5}"
                saved.append(str(dest5))

                # 6) render_0945_diagnostics_seed_training_log_125dpi.png
                exp.resize(1180, 720)
                exp.select_page("diagnostics")
                dp.set_trace_filter("seed_training")
                dp.refresh_trace()
                _save(exp, "render_0945_diagnostics_seed_training_log_125dpi.png")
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
        timeout=150,
    )
    assert res.returncode == 0, f"125% DPI render subprocess failed:\n{res.stdout}\n{res.stderr}"
    return json.loads(res.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.45 Lab Stage A verification checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--render-dir", type=Path, default=None)
    parser.add_argument("--staged-nursery", type=Path, default=None)
    parser.add_argument("--only-renders", action="store_true")
    args = parser.parse_args()

    if args.only_renders:
        out_dir = args.render_dir or (args.stand / "renders-0945")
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
    with tempfile.TemporaryDirectory(prefix="d0945-staged-seed-", dir=tmp_base) as staged_tmp:
        staged_nursery = Path(staged_tmp) / "skynet_seed_nursery"
        results = {
            "group1_integrity_and_ast": check_group1_integrity_and_ast_safety(args.stand),
            "group2_monolithic_ui_and_checkpoints": check_group2_monolithic_learning_checkpoints_and_submenu(
                app, assets, args.stand
            ),
            "group3_bpe8192_and_curriculum2400": check_group3_bpe8192_curriculum2400_and_dual_validator(),
            "group4_ast_calc_and_dual_persona": check_group4_ast_calc_and_dual_persona(),
            "group5_cuda_autostop_calc_and_compat": check_group5_cuda_autostop_calc_gender_and_0944_compat(
                app, assets, args.stand, staged_nursery
            ),
            "group6_guide_guardian_arena_and_log": check_group6_live_guide_guardian_arena_and_5th_log(
                app, assets, args.stand, staged_nursery
            ),
        }
        if args.render_dir is not None:
            results["renders_125dpi"] = export_renders_125dpi(args.render_dir, args.stand, staged_nursery)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
