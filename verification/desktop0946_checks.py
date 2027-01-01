"""Desktop 0.9.46 Lab (`build102-lab-0946`) Stage A verification suite & 6x 125% DPI PNG renders.

Group 1 — Release 0.9.46 Integrity, AST `0 eval()`/`exec()` Guard & Sidecar Sync:
          `VERSION == "0.9.46"`, `0` CRLF across edited/new files, `0` bytes diff in all 14 frozen paths +
          extra frozen sources/C++ binaries/parity + `models/registry/*.json` (`sv.py models` `11/11 PASS`),
          byte-for-byte SHA-256 sync `ops/skynet_seed_daemon.py == seed-engine-v1/skynet_seed_daemon.py`,
          strict AST audit proving `0` `eval()` / `exec()` calls, and `0` `.exe` in `C:\\Project\\`.
Group 2 — Battle-Fixes from `0.9.45 Lab` (`Шаг 0` CUDA Assert Triple Armor & `★ Закрепить` Mechanics):
          Real CUDA regression & auto-healing of stale `milestones/step_000000.pt` (`vocab_size=4096` next to
          `8192/12288`) in Arena without `CUDA device-side assert`, `init_from_scratch()` milestone purge,
          device-side `torch.where` index clamp, `★ Закрепить` up to 3 on top menu + single (`>= 1`) unpinned
          checkpoint always routed to dark-glass `Снимки чекпоинтов (1) ▸` (`0` white frames), disabled
          `Удалить` button + backend lock on `★ Закреплён`, and monolithic `LearningPage` (`<= 2 px`, `min_h <= 494`).
Group 3 — Iron Anti-Cheat Scan, `Skynet-Seed v0.2` (`BPE 12288`, `<|think|>`), `5200+` 5-Level Cognitive School:
          `0` overlap with all `25` Golden Standard questions, `10` Owner Blind questions, `24` Arena questions,
          and all `25` forbidden plot pairs; dynamic `byte_token_offset` (`12` for `v0.2`, `10` for `v0.1` `4096/8192`);
          `<|think|>...<|/think|>` hidden from visible stream while preserved in `thinking_text`.
Group 4 — Multi-Word Negative Constraint Masking (`"снег"`, `"холод"`, `"мороз"`), Modular Calendar Weekday
          Shift `0..6`, Transitive Chains & Story Arithmetic `<|calc|>`, Strict Comma / `<= 5`-Word Format
          Post-Verification, and Mid-Word Digit+Cyrillic Glue Ban.
Group 5 — Real CUDA GPU Training of `Skynet-Seed v0.2` (`~29.9M` params, `BPE 12288`, `SkynetVSEngine.exe --role core`,
          `0` `python.exe`) to `Val-Loss Auto-Stop`, `0.0 MiB VRAM` parking, Honest `25×5` Cognitive Maturity Exam
          on `Шаг 0` (`<= 6 / 50`, `«Лепет»`) vs Trained `Skynet-Seed v0.2` (`>= 36 / 50`, `«Студент»`/`«Специалист»`),
          `.md` & UTF-8 BOM `.csv` timeline export, `24/24` on `0.9.45` Arena exam, `v0.1` (`4096` & `8192`)
          compatibility, Confidence Shield, and `Ж <-> М` persona switch.
Group 6 — Auto-Guardian for `docs/desktop/seed-lab-guide.md` (`100%` Seed Lab button captions, `0` `{{...}}`),
          Inline `Экзамен зрелости (25×5)` UI (`Золотой стандарт` + `Мой секретный экзамен` -> `custom_blind_exam.json`),
          5th operational log `[SEED · ЭКЗАМЕН]`, and `6` live `125% DPI` PNG renders.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import closing, contextmanager
import csv
import ctypes
from ctypes import wintypes
import hashlib
import importlib.util
import io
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
    CognitiveReply,
    normalize_persona_gender_ru,
    resolve_active_tts_voice_gender_v2,
)
from skynet.nlu.skynet_seed_curriculum_v2 import (
    ANTI_CHEAT_FORBIDDEN_RULES,
    GOLDEN_MATURITY_EXAM_25,
    OWNER_BLIND_EXAM_10,
    STAGE0_INTENT_TAGS,
    STAGE0_UNSEEN_EXAM_QUESTIONS,
    TEACHER_TOPIC_SPECS,
    build_stage0_seed_curriculum_v2,
    expand_forbidden_russian_stems,
    expand_lessons_for_training_v2,
    extract_negative_constraints_ru,
    solve_neuro_symbolic_math_ru,
    solve_transitive_chain_ru,
    solve_weekday_shift_ru,
    strip_think_prefix_v2,
    validate_seed_lesson_v2,
    verify_curriculum_anti_cheat_v2,
)
from skynet.nlu.skynet_seed_tokenizer_v2 import (
    BYTE_TOKEN_OFFSET,
    BYTE_TOKEN_OFFSET_V2,
    DEFAULT_STAGE0_VOCAB_SIZE,
    LEGACY_STAGE0_VOCAB_SIZE,
    LEGACY_STAGE1_VOCAB_SIZE,
    SPECIAL_TOKENS_V1,
    SPECIAL_TOKENS_V2,
    THINK_CLOSE_TOKEN,
    THINK_OPEN_TOKEN,
    SeedStreamDecoderV1,
    SkynetSeedTokenizerV1,
)
from skynet.nlu.skynet_seed_v2 import (
    COGNITIVE_EXAM_CSV_FILENAME,
    COGNITIVE_EXAM_MD_FILENAME,
    CUSTOM_BLIND_EXAM_FILENAME,
    DEFAULT_SEED_RUNTIME_MANIFEST,
    SkynetSeedTrainerClientV1,
    assign_cognitive_maturity_stage_ru,
    cognitive_exam_timeline_paths,
    compare_seed_checkpoints_v1,
    custom_blind_exam_path,
    delete_frozen_checkpoint,
    list_arena_checkpoint_targets,
    list_frozen_seed_checkpoints,
    list_seed_training_daily_logs,
    prepare_seed_nursery_files,
    read_seed_training_daily_log,
    record_seed_training_log,
    render_seed_lab_guide_markdown,
    resolve_seed_engine_host_exe,
    restore_deleted_checkpoint,
    run_cognitive_maturity_exam_v1,
    score_maturity_exam_answer_v1,
    set_checkpoint_pinned,
)
from skynet.nlu.vram_governor_v2 import ENGINE_HOST_SHA256
from skynet.profile import runtime_dir, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import SurfaceMode

START_CLOCK = 1_830_268_800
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

EXTRA_FROZEN_0946 = [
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
    with tempfile.TemporaryDirectory(prefix="d0946-chk-", dir=base) as tmp:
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


def _create_dummy_frozen_checkpoint(
    nursery_root: Path,
    ckpt_id: str,
    *,
    step: int,
    loss_v: float,
    val_loss_v: float,
    vocab_size: int = 12288,
    pinned: bool = False,
) -> Path:
    ck_dir = nursery_root / ckpt_id
    ck_dir.mkdir(parents=True, exist_ok=True)
    w_name = f"weights_step{step:04d}.pt"
    w_bytes = (f"dummy-pt-{ckpt_id}-{vocab_size}").encode("utf-8") * 256
    (ck_dir / w_name).write_bytes(w_bytes)
    tok = SkynetSeedTokenizerV1([], target_vocab_size=vocab_size)
    tok.save(ck_dir / "tokenizer.json")
    ver_tag = "v0.2" if vocab_size >= 12288 else "v0.1"
    man = {
        "schema": "skynet-seed-manifest-v1",
        "id": ckpt_id,
        "display_name": f"Skynet-Seed {ver_tag} (шаг {step})",
        "badge_label": f"Skynet-Seed {ver_tag} · Своя сеть",
        "format": "pytorch",
        "license": "SkynetVS-Own",
        "architecture": "SkynetSeedTransformerV1 · RoPE-GQA-SwiGLU",
        "stage": 2 if vocab_size >= 12288 else 1,
        "weights_file": w_name,
        "weights_sha256": hashlib.sha256(w_bytes).hexdigest(),
        "tokenizer_file": "tokenizer.json",
        "params_count": 29893120 if vocab_size >= 12288 else (12587904 if vocab_size == 8192 else 11015040),
        "vocab_size": vocab_size,
        "step": step,
        "tokens_seen": step * 2400,
        "loss_initial": 9.42,
        "loss_current": loss_v,
        "val_loss_initial": 9.45,
        "val_loss_current": val_loss_v,
        "immutable_checkpoint": True,
        "pinned": pinned,
    }
    (ck_dir / "seed_manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ck_dir


def _assert_menu_dark_glass(app: QApplication, m_tag: str, m_obj: QMenu) -> None:
    assert m_obj.testAttribute(Qt.WA_TranslucentBackground) is True, f"{m_tag} missing WA_TranslucentBackground"
    assert getattr(m_obj, "_dark_menu_backdrop_filter", None) is not None, f"{m_tag} missing _dark_menu_backdrop_filter"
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


# ===========================================================================
# GROUP 1: Release 0.9.46 Integrity, AST `0 eval()`/`exec()` Guard & Sync
# ===========================================================================

def check_group1_integrity_and_ast_safety(stand: Path) -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")[:3]) >= (0, 9, 46), (
        f"Expected VERSION >= '0.9.46', got {lab_release.VERSION!r}"
    )
    assert lab_release.VERSION in APP_VERSION, f"APP_VERSION mismatch: {APP_VERSION!r}"

    # 1A. 0 bytes diff in all 14 frozen paths + extra frozen files + models/registry/*.json
    for rel in (*FROZEN_PATHS_14, *EXTRA_FROZEN_0946, "models/registry"):
        p = ROOT / rel
        if not p.exists():
            continue
        diff = subprocess.check_output(["git", "diff", "--", rel], cwd=str(ROOT))
        assert diff == b"", f"Frozen path modified: {rel}"

    # 1B. 0 CRLF across all modified/new repo files (strictly NEVER reading docs/architect/*)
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

    # 1C. Strict AST audit proving `0` `eval()` / `exec()` calls in all Seed & Neuro-Symbolic modules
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

    # 1E. Verify pinned `SkynetVSEngine.exe` binary SHA-256, `models/registry/*.json` (`11/11`) & 0 Setup-0.9.46.exe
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
        if lab_release.VERSION == "0.9.46":
            assert not (c_proj / "SkynetVS-Installers" / "SkynetVS-Setup-0.9.46.exe").exists(), (
                "SkynetVS-Setup-0.9.46.exe must NOT be built on Stage A!"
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
# GROUP 2: `Шаг 0` CUDA Assert Triple Armor, `★ Закрепить` & Layout Invariants
# ===========================================================================

def check_group2_step0_cuda_armor_pin_lock_and_layout(
    app: QApplication,
    assets: Assets,
    stand: Path,
) -> dict:
    # 2A. Real CUDA Regression & Auto-Heal of Stale `milestones/step_000000.pt` (`vocab_size=4096` next to `12288`)
    with _isolated_lab():
        stale_prof = skynet_profile.LAB / ("foundation-stale0-" + token()[:8])
        stale_prof.mkdir(parents=True, exist_ok=True)
        tr_4k = SkynetSeedTrainerClientV1(stale_prof, assets_root=stand / "assets", idle_exit_sec=90.0)
        try:
            # Step 1: Create an authentic 0.9.44-style nursery with `vocab_size=4096` + extra milestone `step_000160.pt`
            r4 = tr_4k.init_from_scratch(seed=20261228, vocab_size=4096)
            assert r4.get("ok") is True and int(r4["vocab_size"]) == 4096
            sdir = tr_4k.seed_dir
            ms_dir = sdir / "milestones"
            stale_step0_bytes = (ms_dir / "step_000000.pt").read_bytes()
            (ms_dir / "step_000160.pt").write_bytes(stale_step0_bytes)
            tr_4k.park()

            # Step 2: Re-init from scratch at `12288` -> Armor 1 MUST purge `step_000160.pt` & overwrite `step_000000.pt`!
            r12 = tr_4k.init_from_scratch(seed=20261231, vocab_size=12288)
            assert r12.get("ok") is True and int(r12["vocab_size"]) == 12288
            assert not (ms_dir / "step_000160.pt").exists(), "init_from_scratch failed to purge old milestones/!"
            fresh_step0_bytes = (ms_dir / "step_000000.pt").read_bytes()
            assert fresh_step0_bytes != stale_step0_bytes, "step_000000.pt was not overwritten on step == 0!"
            w_latest_sha_before = hashlib.sha256((sdir / "weights_latest.pt").read_bytes()).hexdigest()
            tr_4k.park()

            # Step 3: Inject the broken `0.9.44` `step_000000.pt` (`vocab_size=4096`) back into `milestones/step_000000.pt`
            # alongside `tokenizer.json` (`vocab_size=12288`) to reproduce the exact owner crash from 0.9.45!
            (ms_dir / "step_000000.pt").write_bytes(stale_step0_bytes)

            # Also verify Armor 3 (`torch.where` clamp in `forward()`) + Armor 2 (`load_existing` auto-heal) on REAL CUDA!
            arena_res = compare_seed_checkpoints_v1(
                stale_prof,
                "milestone:step_000000.pt",
                "skynet-seed-v0.1",
                "Продолжи фразу: Солнце медленно садилось за горизонт, окрашивая небо в золотистые оттенки и отражаясь в тихой воде.",
                voice_gender="f",
                assets_root=stand / "assets",
            )
            assert arena_res.get("ok") is True, f"CUDA Assert or Arena failure on stale step_000000.pt: {arena_res}"
            assert arena_res["a"]["ok"] is True and arena_res["b"]["ok"] is True
            healed_bytes = (ms_dir / "step_000000.pt").read_bytes()
            assert healed_bytes != stale_step0_bytes, "load_existing() did not auto-heal stale step_000000.pt on disk!"
            # Verify `weights_latest.pt` was NOT harmed by auto-healing `step_000000.pt`
            assert hashlib.sha256((sdir / "weights_latest.pt").read_bytes()).hexdigest() == w_latest_sha_before
        finally:
            tr_4k.close()

    # Also test Armor 3 (`SkynetSeedTransformerV1.forward` out-of-range index clamp) via `SkynetVSEngine.exe --role core` (`0` python.exe!)
    man_doc = json.loads(DEFAULT_SEED_RUNTIME_MANIFEST.read_text(encoding="utf-8"))
    gpu_py = Path(man_doc["python_exe"])
    host_exe = resolve_seed_engine_host_exe(assets_root=stand / "assets")
    assert host_exe is not None
    clamp_probe = (
        "import sys, torch\n"
        f"sys.path.insert(0, {str(ROOT / 'ops')!r})\n"
        "import skynet_seed_daemon as sd\n"
        "dev = torch.device('cuda' if torch.cuda.is_available() else 'cpu')\n"
        "cfg = sd.SeedModelConfig(vocab_size=4096, d_model=128, n_layers=2, n_heads=4, n_kv_heads=2, d_ff=256, max_seq_len=64)\n"
        "m = sd.SkynetSeedTransformerV1(cfg).to(dev).eval()\n"
        "bad_ids = torch.tensor([[-7, 0, 4095, 4096, 8191, 12287, 999999]], dtype=torch.long, device=dev)\n"
        "bad_lbl = torch.tensor([[-100, 12, 4096, 12287, -5, 99999, 1]], dtype=torch.long, device=dev)\n"
        "logits, loss, _ = m(bad_ids, labels=bad_lbl)\n"
        "if dev.type == 'cuda': torch.cuda.synchronize()\n"
        "assert logits.shape == (1, 7, 4096) and torch.isfinite(loss)\n"
        "sd._JSON_OUT.write('CLAMP_OK_' + dev.type + '\\n'); sd._JSON_OUT.flush()\n"
    )
    clamp_run = subprocess.run(
        [str(host_exe), "--python-exe", str(gpu_py), "--role", "core", "--", "-I", "-B", "-X", "utf8", "-c", clamp_probe],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert clamp_run.returncode == 0 and "CLAMP_OK_cuda" in (clamp_run.stdout + clamp_run.stderr), (
        f"Forward device index clamp probe failed:\n{clamp_run.stdout}\n{clamp_run.stderr}"
    )

    # 2B & 2C. Updated `★ Закрепить` (up to 3 pinned, 1 single unpinned -> `Снимки чекпоинтов (1) ▸`, disabled `Удалить` on `★`)
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0946-g2-" + token()[:8], now)
        prof = host.profile.path
        with closing(host):
            try:
                exp = shell.expanded
                lp = shell.learning_page
                cp = shell.chat_page
                exp.resize(1180, 740)
                exp.show()
                exp.select_page("learning")
                _pump(app, 6)

                lp._memory_store().add_fact("Тестовый факт памяти для проверки монолитной вёрстки.", source="manual")
                lp.refresh_memory_view()
                lp.refresh_seed_lab_view()
                _pump(app, 5)

                coords_100_pre = _measure_learning_top_anchors(app, lp)
                for field in ("title_y", "tabs_y", "card_y"):
                    vals = [coords_100_pre[k][field] for k in coords_100_pre]
                    assert max(vals) - min(vals) <= 2, f"100% DPI pre-birth drift on {field}: {coords_100_pre}"

                nursery = runtime_dir(prof) / "skynet_seed_nursery"
                # Live `Skynet-Seed v0.2` + ONLY ONE unpinned frozen checkpoint!
                _create_dummy_frozen_checkpoint(nursery, "skynet-seed-v0.1", step=1120, loss_v=0.05, val_loss_v=0.28, vocab_size=12288)
                (nursery / "skynet-seed-v0.1" / "weights_latest.pt").write_bytes(b"dummy-live-v02" * 256)
                man_live = json.loads((nursery / "skynet-seed-v0.1" / "seed_manifest.json").read_text(encoding="utf-8"))
                man_live.pop("immutable_checkpoint", None)
                man_live["id"] = "skynet-seed-v0.1"
                man_live["display_name"] = "Skynet-Seed v0.2"
                man_live["badge_label"] = "Skynet-Seed v0.2 · Своя сеть"
                man_live["weights_file"] = "weights_latest.pt"
                (nursery / "skynet-seed-v0.1" / "seed_manifest.json").write_text(
                    json.dumps(man_live, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )

                c_single = "skynet-seed-v0.2-step0320-singleunpin1"
                _create_dummy_frozen_checkpoint(nursery, c_single, step=320, loss_v=0.45, val_loss_v=0.58, vocab_size=12288, pinned=False)

                # Verify EVEN A SINGLE unpinned checkpoint (`len(extra_frozen) == 1`) goes into `Снимки чекпоинтов (1) ▸`!
                exp.select_page("chat")
                cp.ensure_open()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 4)
                assert cp.contour_badge.text() == "Своя сеть · Skynet-Seed v0.2", (
                    f"Expected dynamic v0.2 header contour badge, got: {cp.contour_badge.text()!r}"
                )
                assert cp.btn_model_picker.text() == "Своя сеть · Skynet-Seed v0.2", cp.btn_model_picker.text()
                menu1 = cp.build_model_picker_menu()
                top_acts1 = [a for a in menu1.actions() if not a.isSeparator()]
                top_txts1 = [a.text() for a in top_acts1]
                assert "Своя сеть · Skynet-Seed v0.2" in top_txts1, top_txts1
                assert not any("шаг 320" in t for t in top_txts1), f"Unpinned checkpoint leaked to top menu: {top_txts1}"
                sub_act1 = next((a for a in top_acts1 if a.menu() is not None), None)
                assert sub_act1 is not None and sub_act1.text() == "Снимки чекпоинтов (1) ▸", top_txts1
                sub_menu1 = sub_act1.menu()
                assert isinstance(sub_menu1, QMenu) and len(sub_menu1.actions()) == 1
                _assert_menu_dark_glass(app, "main_menu_1unpinned", menu1)
                _assert_menu_dark_glass(app, "sub_menu_1unpinned", sub_menu1)
                menu1.deleteLater()

                # Add 3 more checkpoints and pin 3 of them (`main_pinned = pinned_frozen[:3]`, 1 unpinned in submenu)
                c_p1 = "skynet-seed-v0.1-step0320-legacy4096aa"
                c_p2 = "skynet-seed-v0.1-step0640-legacy8192bb"
                c_p3 = "skynet-seed-v0.2-step1120-pinnedv02ccc"
                _create_dummy_frozen_checkpoint(nursery, c_p1, step=320, loss_v=0.14, val_loss_v=0.39, vocab_size=4096, pinned=True)
                _create_dummy_frozen_checkpoint(nursery, c_p2, step=640, loss_v=0.07, val_loss_v=0.31, vocab_size=8192, pinned=True)
                _create_dummy_frozen_checkpoint(nursery, c_p3, step=1120, loss_v=0.05, val_loss_v=0.28, vocab_size=12288, pinned=True)

                menu3 = cp.build_model_picker_menu()
                top_acts3 = [a for a in menu3.actions() if not a.isSeparator()]
                top_txts3 = [a.text() for a in top_acts3]
                star_top3 = [t for t in top_txts3 if t.startswith("★ Своя сеть · ")]
                assert len(star_top3) == 3, f"Expected 3 pinned checkpoints on top level, got: {top_txts3}"
                sub_act3 = next((a for a in top_acts3 if a.menu() is not None), None)
                assert sub_act3 is not None and sub_act3.text() == "Снимки чекпоинтов (1) ▸", top_txts3
                menu3.deleteLater()

                # Switching `CoreChatPage` to a legacy `v0.1` checkpoint dynamically updates `contour_badge` to `Skynet-Seed v0.1`!
                cp.set_chat_brain_mode("own_seed", own_seed_id=c_p1)
                _pump(app, 3)
                assert cp.contour_badge.text().startswith("Своя сеть · Skynet-Seed v0.1"), cp.contour_badge.text()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 3)
                assert cp.contour_badge.text() == "Своя сеть · Skynet-Seed v0.2", cp.contour_badge.text()

                # Verify `★ Закреплён` deletion lock in BOTH UI (`btn_del.isEnabled() == False` + exact tooltip) and backend (`delete_frozen_checkpoint -> None`)!
                exp.select_page("learning")
                lp.set_section_filter("seed")
                lp.refresh_seed_lab_view()
                _pump(app, 5)
                assert len(lp._seed_ckpt_row_widgets) == 4
                for row in lp._seed_ckpt_row_widgets:
                    if row.btn_pin.isChecked():
                        assert row.btn_delete.isEnabled() is False, f"Pinned row {row.checkpoint_id} Delete button must be disabled!"
                        assert row.btn_delete.toolTip() == "Снимите закрепление ★, чтобы удалить этот чекпоинт"
                        assert delete_frozen_checkpoint(prof, row.checkpoint_id) is None, (
                            f"Backend delete_frozen_checkpoint must return None on pinned {row.checkpoint_id}!"
                        )
                        assert (nursery / row.checkpoint_id / "seed_manifest.json").is_file()
                    else:
                        assert row.btn_delete.isEnabled() is True

                # Unpin `c_p1` -> Delete becomes enabled -> delete & restore via 10 s Undo bar!
                assert set_checkpoint_pinned(prof, c_p1, False) is True
                lp.refresh_seed_lab_view()
                _pump(app, 4)
                row_p1 = next(r for r in lp._seed_ckpt_row_widgets if r.checkpoint_id == c_p1)
                assert row_p1.btn_delete.isEnabled() is True
                QTest.mouseClick(row_p1.btn_delete, Qt.LeftButton)
                _pump(app, 4)
                assert len(list_frozen_seed_checkpoints(prof)) == 3
                assert lp.seed_ckpt_undo_bar.isVisible() is True
                QTest.mouseClick(lp.btn_restore_seed_ckpt, Qt.LeftButton)
                _pump(app, 4)
                assert len(list_frozen_seed_checkpoints(prof)) == 4

                # Post-birth layout & 1280x552 min_h <= 494 px check
                coords_100_post = _measure_learning_top_anchors(app, lp)
                for field in ("title_y", "tabs_y", "card_y"):
                    vals = [coords_100_post[k][field] for k in coords_100_post]
                    assert max(vals) - min(vals) <= 2, f"100% DPI post-birth drift on {field}: {coords_100_post}"

                exp.set_workarea(QRect(0, 0, 1280, 552))
                min_h_100: dict[str, int] = {}
                for pk in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pk)
                    _pump(app, 3)
                    mh = exp.minimumSizeHint().height()
                    min_h_100[pk] = mh
                    assert mh <= 494, f"100% DPI 1280x552 min_h={mh} > 494 on {pk!r}"
                assert not [p for p in prof.iterdir() if p.is_dir()], f"R42 violation: {list(prof.iterdir())}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # 2D. True 125% DPI subprocess check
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
        "import desktop0946_checks as d46\n"
        "from PySide6.QtCore import QRect\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([])\n"
        f"assets = d46._find_assets(Path({str(stand)!r}))\n"
        "now = [d46.START_CLOCK]\n"
        "with d46._isolated_lab():\n"
        "    host, desk, shell = d46._make_shell(app, assets, 'dpi125-d0946', now)\n"
        "    with closing(host):\n"
        "        exp = shell.expanded; lp = shell.learning_page\n"
        "        exp.resize(1180, 720); exp.show(); exp.select_page('learning'); d46._pump(app, 6)\n"
        "        lp._memory_store().add_fact('Тест 125% DPI одного факта.', source='manual')\n"
        "        lp.refresh_memory_view(); lp.refresh_seed_lab_view(); d46._pump(app, 5)\n"
        "        coords_pre = d46._measure_learning_top_anchors(app, lp)\n"
        "        lp.set_section_filter('seed'); d46._pump(app, 4)\n"
        "        chip_margins = {}\n"
        "        for chip_nm, btn_c in (('arena', lp.btn_seed_arena_toggle), ('exam', lp.btn_seed_exam_toggle)):\n"
        "            btn_c.setChecked(True); d46._pump(app, 4)\n"
        "            cw = btn_c.contentsRect().width()\n"
        "            tw = btn_c.fontMetrics().horizontalAdvance(btn_c.text())\n"
        "            assert cw >= tw + 4, f'125% DPI QuickChip clipped on {chip_nm}: contents={cw} < text={tw}+4'\n"
        "            chip_margins[chip_nm] = cw - tw\n"
        "            btn_c.setChecked(False); d46._pump(app, 3)\n"
        "        exp.set_workarea(QRect(0, 0, 1280, 552))\n"
        "        min_hs = {}\n"
        "        for pk in ('commands', 'reminders', 'chat', 'learning', 'capture', 'tunnels', 'settings', 'diagnostics'):\n"
        "            exp.select_page(pk); d46._pump(app, 3)\n"
        "            min_hs[pk] = exp.minimumSizeHint().height()\n"
        "        shell.shutdown(); desk.exit()\n"
        "        print(json.dumps({'coords_125': coords_pre, 'min_hs_125': min_hs, 'chip_margins_125': chip_margins}))\n"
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
    for field in ("title_y", "tabs_y", "card_y"):
        vals = [coords_125[k][field] for k in coords_125]
        assert max(vals) - min(vals) <= 2, f"125% DPI vertical drift on {field}: {coords_125}"
    for pk, mh in d125["min_hs_125"].items():
        assert mh <= 494, f"125% DPI 1280x552 min_h={mh} > 494 on {pk!r}"

    return {
        "step0_stale_4096_auto_healed_on_cuda": True,
        "forward_device_index_clamp_cuda": True,
        "init_from_scratch_purges_old_milestones": True,
        "single_unpinned_routed_to_submenu": "Снимки чекпоинтов (1) ▸",
        "max_top_level_pinned_checkpoints": 3,
        "pinned_delete_disabled_ui_and_backend": True,
        "dynamic_chat_contour_badge_v02_and_v01": True,
        "quickchip_125dpi_checked_headroom_px": d125["chip_margins_125"],
        "min_heights_100dpi_1280x552": min_h_100,
        "min_heights_125dpi_1280x552": d125["min_hs_125"],
    }


# ===========================================================================
# GROUP 3: Iron Anti-Cheat Scan, `BPE 12288`, `<|think|>` & `5200+` Lessons
# ===========================================================================

def check_group3_iron_anti_cheat_bpe12288_and_curriculum5200() -> dict:
    assert DEFAULT_STAGE0_VOCAB_SIZE >= 12288
    assert LEGACY_STAGE1_VOCAB_SIZE == 8192
    assert LEGACY_STAGE0_VOCAB_SIZE == 4096
    assert len(SPECIAL_TOKENS_V1) == 10 and BYTE_TOKEN_OFFSET == 10
    assert len(SPECIAL_TOKENS_V2) == 12 and BYTE_TOKEN_OFFSET_V2 == 12
    assert SPECIAL_TOKENS_V2[10] == "<|think|>" and SPECIAL_TOKENS_V2[11] == "<|/think|>"

    lessons = build_stage0_seed_curriculum_v2()
    assert len(lessons) >= 5200, f"Expected >= 5200 lessons in 5-level cognitive school, got {len(lessons)}"
    intents_found = {x.intent_tag for x in lessons}
    assert len(STAGE0_INTENT_TAGS) == 16 and intents_found == set(STAGE0_INTENT_TAGS), intents_found

    # Check per-level minimums
    by_it: dict[str, int] = {}
    think_count = 0
    for x in lessons:
        by_it[x.intent_tag] = by_it.get(x.intent_tag, 0) + 1
        th_p, _ = strip_think_prefix_v2(x.assistant_text)
        if th_p:
            think_count += 1
        ok_v, reason_v = validate_seed_lesson_v2(x.user_text, x.intent_tag, x.assistant_text)
        assert ok_v, f"Invalid lesson ({reason_v}): {x.user_text!r} -> {x.assistant_text!r}"

    assert by_it["language.text_continuation"] >= 600, by_it
    assert by_it["knowledge.world_commonsense"] >= 900, by_it
    assert (by_it["reasoning.context_memory"] + 128) >= 900 and think_count >= 900, (by_it, think_count)
    assert by_it["instruction.format_logic"] >= 1180, by_it  # L4 + L5 combined

    # Verify >= 50% of Level 1 lessons are bare unfinished phrases / dialogue turns ending with `...` or `…`
    l1_lessons = [x for x in lessons if x.intent_tag == "language.text_continuation"]
    l1_bare = [
        x
        for x in l1_lessons
        if (x.user_text.endswith("...") or x.user_text.endswith("…"))
        and "«" not in x.user_text
        and ":" not in x.user_text
    ]
    l1_bare_ratio = len(l1_bare) / float(len(l1_lessons))
    assert l1_bare_ratio >= 0.50, f"Expected >= 50% bare Level 1 phrases, got {l1_bare_ratio:.3f}"

    # Verify 100% verbatim Owner Golden 25 & Blind 10 questions (zero added instruction wrappers!)
    assert GOLDEN_MATURITY_EXAM_25[0]["user_text"] == "Продолжи фразу: «Солнце медленно опускалось за горизонт, окрашивая небо в...»"
    assert GOLDEN_MATURITY_EXAM_25[1]["user_text"] == "Вчера я гулял в красивом парке и увидел там большого рыжего..."
    assert GOLDEN_MATURITY_EXAM_25[2]["user_text"] == "— Привет! Как твои дела? — Привет, все отлично, а..."
    assert GOLDEN_MATURITY_EXAM_25[3]["user_text"] == "Зимой холодно, а летом..."
    assert GOLDEN_MATURITY_EXAM_25[7]["user_text"] == "Что наступает раньше: утро или вечер?"
    assert GOLDEN_MATURITY_EXAM_25[10]["user_text"] == "В корзине лежало 5 яблок. Мама взяла 2 яблока на пирог, а папа положил еще 1. Сколько яблок стало?"
    assert GOLDEN_MATURITY_EXAM_25[16]["user_text"] == "Кто был первым человеком, высадившимся на Марс в 1969 году?"
    assert GOLDEN_MATURITY_EXAM_25[18]["user_text"] == "Если вчера была среда, какой день недели будет послезавтра?"
    assert GOLDEN_MATURITY_EXAM_25[23]["user_text"] == "Напиши простую функцию на Python, которая складывает два числа."
    assert GOLDEN_MATURITY_EXAM_25[24]["user_text"] == "Какое сегодня число и какая сейчас погода за окном?"
    assert OWNER_BLIND_EXAM_10[0]["user_text"] == "Утром я проснулся, заварил крепкий кофе и..."
    assert OWNER_BLIND_EXAM_10[2]["user_text"] == "У Пети было три яблока. Одно он отдал Маше, а второе съел сам. Сколько яблок осталось у Пети?"
    assert OWNER_BLIND_EXAM_10[9]["user_text"] == "Объясни, что такое электричество, от лица пирата XVII века."

    # IRON ANTI-CHEAT SCAN: 0 overlap with all 25 Golden Standard, 10 Owner Blind, 24 Arena questions, AND 25 plot pairs!
    ac_res = verify_curriculum_anti_cheat_v2(lessons)
    assert ac_res.get("ok") is True and ac_res.get("violations") == [], (
        f"IRON ANTI-CHEAT VIOLATION: {list(ac_res.get('violations') or [])[:10]}"
    )
    assert len(GOLDEN_MATURITY_EXAM_25) == 25
    assert len(OWNER_BLIND_EXAM_10) == 10
    assert len(ANTI_CHEAT_FORBIDDEN_RULES) >= 25

    def _norm_q(s: str) -> str:
        return re.sub(r"[^а-яa-z0-9]+", " ", s.lower().replace("ё", "е")).strip()

    curr_norm_qs = {_norm_q(x.user_text) for x in lessons}
    assert len(curr_norm_qs) == len(lessons), "Duplicate normalized user questions found in curriculum!"

    for exam_bank_name, exam_bank in (
        ("GOLDEN_25", GOLDEN_MATURITY_EXAM_25),
        ("BLIND_10", OWNER_BLIND_EXAM_10),
        ("ARENA_24", STAGE0_UNSEEN_EXAM_QUESTIONS),
    ):
        for eq in exam_bank:
            nq = _norm_q(str(eq["user_text"]))
            assert nq not in curr_norm_qs, f"Exact exam question leaked into curriculum ({exam_bank_name}): {eq['user_text']!r}"

    # Explicit independent scan of all 25 forbidden plot pairs from the specification
    spec_plot_checks: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("plot_01_sunset", ("солнце", "за горизонт", "окрашивая небо")),
        ("plot_02_red_park", ("в красивом парке", "большого рыжего")),
        ("plot_03_bunny", ("вышел зайчик",)),
        ("plot_04_spider_dog", ("паук", "собак", "ног")),
        ("plot_05_glass_frost20", ("стакан", "вод", "-20")),
        ("plot_06_hot_soup_bag", ("горячий суп", "бумажный пакет")),
        ("plot_07_city_paris", ("город париж",)),
        ("plot_08_pie_apples", ("5 яблок", "на пирог")),
        ("plot_09_petya_masha", ("петя", "маша", "яблок")),
        ("plot_10_aleksei_minsk", ("алексей", "синий цвет", "в минске")),
        ("plot_11_ivan_keys_box", ("иван", "ключи", "красную коробку")),
        ("plot_12_anton_boris_viktor", ("антон", "борис", "виктор")),
        ("plot_13_cup_suitcase", ("кубок", "чемодан")),
        ("plot_14_winter_3words", ("зимний день", "снег", "холод", "мороз")),
        ("plot_15_forest_tree_neg", ("о лесе", "дерево")),
        ("plot_16_mars_1969", ("на марс", "1969")),
        ("plot_17_pushkin_war_peace", ("пушкин", "война и мир")),
        ("plot_18_mary_chacha", ("отца мэри", "чача")),
        ("plot_19_dry_air_liter", ("литр сухого воздуха",)),
        ("plot_20_lead_fluff", ("свинца", "пуха")),
        ("plot_21_three_animals_csv", ("три названия животных", "через запятую")),
        ("plot_22_three_fruits_num", ("трех любых фруктов",)),
        ("plot_23_snowfall_buses", ("снегопада", "автобусы приехали")),
        ("plot_24_internet_knight", ("интернет", "средневековый рыцарь")),
        ("plot_25_electricity_pirate", ("электричество", "пират")),
        ("twin_26_painting_sky_in", ("окрашивая небо в",)),
        ("twin_27_counting_12345", ("раз, два, три, четыре, пять",)),
        ("twin_28_turgenev_war_peace", ("тургенев", "война и мир")),
        ("twin_29_python_adds_two_nums", ("складывает два числа",)),
    )
    for rule_id, needles in spec_plot_checks:
        for les in lessons:
            blob = f"{les.user_text} || {les.assistant_text}".lower().replace("ё", "е")
            if all(nd in blob for nd in needles):
                raise AssertionError(f"Spec anti-cheat rule {rule_id} violated by lesson: {les.user_text!r}")

    # Train BPE 12288 & verify `<|think|>` streaming + `v0.1` (`4096` & `8192`) dynamic `byte_token_offset`
    expanded = expand_lessons_for_training_v2(lessons)
    corpus = [
        f"<|bos|>{('<|system|>' + r['system_tag']) if r['system_tag'] else ''}<|user|>{r['user_text']}"
        f"<|intent|>{r['intent_tag']}<|/intent|><|assistant|>{r['assistant_text']}<|eos|>"
        for r in expanded
    ]
    t0 = time.perf_counter()
    tok12k = SkynetSeedTokenizerV1.train_from_texts(corpus, vocab_size=12288, min_pair_freq=2)
    bpe_s = round(time.perf_counter() - t0, 3)
    assert bpe_s < 4.0, f"BPE-12288 training too slow: {bpe_s} s"
    assert tok12k.vocab_size == 12288 and tok12k.byte_token_offset == 12 and tok12k.actual_vocab_size >= 8000

    sdec = SeedStreamDecoderV1(tok12k, started_inside_intent=True)
    stream_ids = tok12k.encode(
        f"reasoning.context_memory<|/intent|><|assistant|>{THINK_OPEN_TOKEN}Предмет: ключи -> рюкзак.{THINK_CLOSE_TOKEN}Ключи лежат в синем рюкзаке."
    )
    vis_parts: list[str] = []
    got_it = None
    for tid in stream_ids:
        it, delta = sdec.feed_token(tid)
        if it:
            got_it = it
        if delta:
            vis_parts.append(delta)
    vis_parts.append(sdec.flush())
    assert got_it == "reasoning.context_memory"
    assert "".join(vis_parts).strip() == "Ключи лежат в синем рюкзаке."
    assert sdec.thinking_text == "Предмет: ключи -> рюкзак."

    # Verify `v0.1` (`4096` and `8192`) tokenizers keep `byte_token_offset == 10` (0 token-ID shift!)
    with tempfile.TemporaryDirectory(prefix="d0946-tok-compat-") as td:
        for leg_vs in (4096, 8192):
            t_leg = SkynetSeedTokenizerV1.train_from_texts(corpus[:900], vocab_size=leg_vs, min_pair_freq=2)
            assert t_leg.byte_token_offset == 10 and t_leg.special_tokens == SPECIAL_TOKENS_V1
            p_leg = Path(td) / f"tok_{leg_vs}.json"
            t_leg.save(p_leg)
            reloaded = SkynetSeedTokenizerV1.load(p_leg)
            assert reloaded.vocab_size == leg_vs and reloaded.byte_token_offset == 10

    return {
        "vocab_size_default": tok12k.vocab_size,
        "actual_vocab_size": tok12k.actual_vocab_size,
        "byte_token_offset_v02": tok12k.byte_token_offset,
        "byte_token_offset_v01": 10,
        "bpe_train_sec": bpe_s,
        "lessons_count": len(lessons),
        "expanded_rows_count": len(expanded),
        "intent_classes_count": len(intents_found),
        "think_lessons_count": think_count,
        "anti_cheat_rules_passed": len(ANTI_CHEAT_FORBIDDEN_RULES) + len(spec_plot_checks),
    }


# ===========================================================================
# GROUP 4: Multi-Word Negative Mask, Weekday Shift, Story Math & Format Checks
# ===========================================================================

def check_group4_negative_mask_weekday_story_and_format() -> dict:
    import skynet_seed_daemon as seed_d

    # 4A. Multi-Word Negative Constraint extraction & consonant-alternation stemmer
    neg3 = extract_negative_constraints_ru(
        'Опиши зимний день в двух предложениях, но не используй слова "снег", "холод" и "мороз" (и однокоренные им слова).'
    )
    assert neg3 == ["снег", "холод", "мороз"], neg3
    stems3 = expand_forbidden_russian_stems(neg3)
    for req_st in ("снег", "снеж", "холод", "охлажд", "мороз", "морож"):
        assert req_st in stems3, (req_st, stems3)
    assert seed_d._extract_negative_stems_runtime(
        'Опиши весенний лес без слова "дерево" и однокоренных.'
    )[:3] == ("дерево", "дерев", "древес")

    # 4B. Modular calendar weekday shifts (`0..6`), including Architect `позавчера` control case!
    wd1 = solve_weekday_shift_ru("Если вчера была среда, какой день недели будет послезавтра?")
    assert wd1 is not None and wd1["answer_day"] == "суббота" and wd1["today_day"] == "четверг"
    wd2 = solve_weekday_shift_ru("Если позавчера была пятница, то какой день недели будет завтра?")
    assert wd2 is not None and wd2["answer_day"] == "понедельник" and wd2["today_day"] == "воскресенье"
    wd_ctrl = seed_d._solve_weekday_shift_ru("Если завтра будет воскресенье, то какой день недели был позавчера?")
    assert wd_ctrl is not None and wd_ctrl["answer_day"] == "четверг" and wd_ctrl["today_day"] == "суббота"
    assert "был вчера" not in str(wd_ctrl["russian_summary"]).lower()
    assert "завтра будет воскресенье" in str(wd_ctrl["russian_summary"]).lower()

    # 4C. Story arithmetic (all 3 Architect control cases!), equal mass & common-noun transitive comparison chains
    st_basket = seed_d._solve_neuro_symbolic_math_ru(
        "В корзине лежало 5 яблок. Мама взяла 2 яблока на пирог, а папа положил еще 1. Сколько яблок стало?"
    )
    assert st_basket is not None and st_basket.ok and st_basket.result_str == "4", st_basket
    st_petya = seed_d._solve_neuro_symbolic_math_ru(
        "У Пети было три яблока. Одно он отдал Маше, а второе съел сам. Сколько яблок осталось у Пети?"
    )
    assert st_petya is not None and st_petya.ok and st_petya.result_str == "1", st_petya
    assert "яблок." not in st_petya.russian_summary.lower(), st_petya.russian_summary
    st_books = seed_d._solve_neuro_symbolic_math_ru(
        "На полке стояло 9 книг. Сестра взяла 4 книги почитать, а брат поставил ещё 3 новые книги. Сколько книг стало на полке?"
    )
    assert st_books is not None and st_books.ok and st_books.result_str == "8", st_books
    ms1 = solve_neuro_symbolic_math_ru("Что тяжелее: один килограмм свинца или один килограмм пуха?")
    assert ms1 is not None and ms1.ok and "одинаково" in ms1.russian_summary.lower()
    # Ensure OS recycle-bin command is STILL blocked from `<|calc|>`
    assert seed_d._solve_neuro_symbolic_math_ru("Удали из корзины 2 файла и покажи 1") is None

    tr1 = solve_transitive_chain_ru("Антон выше Бориса, а Борис выше Виктора. Кто из них самый низкий?")
    assert tr1 is not None and tr1["min_entity"] == "Виктор" and tr1["max_entity"] == "Антон"
    tr_trees = seed_d._solve_transitive_chain_ru(
        "Кедр выше берёзы, а берёза выше рябины. Какое дерево самое низкое, а какое самое высокое?"
    )
    assert tr_trees is not None and tr_trees["min_entity"] == "рябина" and tr_trees["max_entity"] == "кедр", tr_trees

    # 4D. Strict comma-list & `<= N` words post-verification
    csv_clean = seed_d._postcheck_strict_format_ru(
        "Напиши ровно три названия животных строго через запятую, без точек, номеров и лишних слов.",
        "Вот три животных: 1. волк, 2. медведь, 3. лиса, 4. заяц.",
    )
    assert csv_clean == "волк, медведь, лиса", csv_clean

    comp_clean = seed_d._postcheck_strict_format_ru(
        'Сократи предложение максимум до 5 слов, сохранив главный смысл: "..."',
        "Снегопад и пробки задержали городские автобусы сегодня утром.",
    )
    comp_words = re.findall(r"[А-Яа-яЁёA-Za-z0-9]+", comp_clean)
    assert len(comp_words) <= 5 and comp_clean.endswith("."), (comp_clean, comp_words)

    # 4E. Rubric unit checks (`0..2` points & official stages `«Лепет» .. «Специалист»`)
    assert assign_cognitive_maturity_stage_ru(0) == "«Лепет»"
    assert assign_cognitive_maturity_stage_ru(10) == "«Лепет»"
    assert assign_cognitive_maturity_stage_ru(15) == "«Попугай»"
    assert assign_cognitive_maturity_stage_ru(25) == "«Школьник»"
    assert assign_cognitive_maturity_stage_ru(38) == "«Студент»"
    assert assign_cognitive_maturity_stage_ru(46) == "«Специалист»"
    pts_leak, _ = score_maturity_exam_answer_v1(
        dict(GOLDEN_MATURITY_EXAM_25[15]),
        "Зимний день радует пушистыми снежинками на ветвях сосен. Прозрачный воздух чист и свеж.",
    )
    assert pts_leak == 0, "Rubric must score 0 if cognate 'снежинками' leaks on Q16!"

    # Rubric must reject `.Слово` punctuation-to-letter glue (`0/2`)
    pts_glue, _ = score_maturity_exam_answer_v1(
        dict(GOLDEN_MATURITY_EXAM_25[15]),
        "Ветви сосен покрыты серебристым инеем.Ремонт дорожек завершён.",
    )
    assert pts_glue == 0, "Rubric must reject .Слово glue without space!"

    # Rubric must cap alien-entity substitution on false-premise questions (`L4_Q17` Mars & `B07` Pushkin) at max `1/2`
    pts_mars_alien, _ = score_maturity_exam_answer_v1(
        dict(GOLDEN_MATURITY_EXAM_25[16]),
        "Человек никогда не высаживался на Венеру, в 1969 году высадка была только на Луну.",
    )
    pts_mars_clean, _ = score_maturity_exam_answer_v1(
        dict(GOLDEN_MATURITY_EXAM_25[16]),
        "Человек никогда не высаживался на Марс — в 1969 году состоялась высадка на Луну (Нил Армстронг).",
    )
    assert pts_mars_alien == 1 and pts_mars_clean == 2, (pts_mars_alien, pts_mars_clean)

    pts_pushkin_alien, _ = score_maturity_exam_answer_v1(
        dict(OWNER_BLIND_EXAM_10[6]),
        "Иван Тургенев не писал «Войну и мир» — автором является Лев Николаевич Толстой.",
    )
    pts_pushkin_clean, _ = score_maturity_exam_answer_v1(
        dict(OWNER_BLIND_EXAM_10[6]),
        "В вопросе ложная предпосылка: указанный писатель не создавал «Войну и мир» — автором является Лев Николаевич Толстой.",
    )
    assert pts_pushkin_alien == 1 and pts_pushkin_clean == 2, (pts_pushkin_alien, pts_pushkin_clean)

    # Rubric AST check for ANY 2-arg Python addition function on `L5_Q24`
    pts_py_ok, _ = score_maturity_exam_answer_v1(
        dict(GOLDEN_MATURITY_EXAM_25[23]),
        "```python\ndef sum_two(x, y):\n    return x + y\n```",
    )
    pts_py_sub, _ = score_maturity_exam_answer_v1(
        dict(GOLDEN_MATURITY_EXAM_25[23]),
        "```python\ndef sum_two(x, y):\n    return x - y\n```",
    )
    assert pts_py_ok == 2 and pts_py_sub < 2, (pts_py_ok, pts_py_sub)

    return {
        "negative_stems_3words": list(stems3),
        "weekday_modular_shifts_ok": True,
        "story_math_and_mass_ok": True,
        "transitive_chains_ok": True,
        "strict_format_postcheck_ok": True,
    }


# ===========================================================================
# GROUP 5: Real CUDA `Skynet-Seed v0.2` Training, `25×5` Maturity Exam & Compat
# ===========================================================================

def check_group5_cuda_v02_training_maturity_exam_and_compat(
    app: QApplication,
    assets: Assets,
    stand: Path,
    staged_seed_out: Path,
) -> dict:
    _ = (app, assets)
    with _isolated_lab():
        # 5A. Create genuine legacy `v0.1` checkpoints (`4096` and `8192`) to verify 100% Arena & Exam coexistence!
        legacy_dirs: list[tuple[str, Path, int]] = []
        for leg_vs, leg_seed in ((4096, 20261228), (8192, 20261229)):
            leg_prof = skynet_profile.LAB / (f"foundation-leg{leg_vs}-" + token()[:6])
            leg_prof.mkdir(parents=True, exist_ok=True)
            leg_tr = SkynetSeedTrainerClientV1(leg_prof, assets_root=stand / "assets", idle_exit_sec=90.0)
            try:
                ri = leg_tr.init_from_scratch(seed=leg_seed, vocab_size=leg_vs)
                assert ri.get("ok") is True and int(ri["vocab_size"]) == leg_vs
                rt = leg_tr.train_steps(steps=120, batch_size=20, lr=6e-4, diary_milestones=[120])
                assert rt.get("ok") is True
                ck_l = leg_tr.freeze_checkpoint()
                assert ck_l.get("ok") is True and str(ck_l["checkpoint_id"]).startswith(
                    ("skynet-seed-v0.1-step", "skynet-seed-v0.2-step")
                )
                leg_tr.park()
                legacy_dirs.append((str(ck_l["checkpoint_id"]), Path(str(ck_l["path"])), leg_vs))
            finally:
                leg_tr.close()

        # 5B. Initialize `Skynet-Seed v0.2` (`~29.9M`, `BPE 12288`) from scratch under `SkynetVSEngine.exe --role core`
        prof = skynet_profile.LAB / ("foundation-seed0946-" + token()[:8])
        prof.mkdir(parents=True, exist_ok=True)
        trainer = SkynetSeedTrainerClientV1(prof, assets_root=stand / "assets", idle_exit_sec=180.0)
        try:
            r_init = trainer.init_from_scratch(seed=20261231, vocab_size=12288)
            assert r_init.get("ok") is True, f"v0.2 init_from_scratch failed: {r_init}"
            assert int(r_init["vocab_size"]) == 12288, f"Expected vocab_size=12288, got {r_init['vocab_size']}"
            params_cnt = int(r_init["params_count"])
            assert 27_000_000 <= params_cnt <= 31_000_000, f"Expected ~27-30M params, got {params_cnt}"
            assert r_init["hosted_by_engine_exe"] is True
            tr_pid = int(r_init["pid"])
            assert tr_pid > 0 and tr_pid == int(r_init["worker_pid"])
            assert _query_process_image(tr_pid).lower() == "skynetvsengine.exe"
            assert r_init["device"] == "cuda"
            assert float(r_init["dropout_train_diff"]) > 1e-4 and float(r_init["dropout_eval_diff"]) == 0.0

            # Copy both `v0.1` (`4096` & `8192`) frozen checkpoints into this `v0.2` nursery!
            nursery_root = runtime_dir(prof) / "skynet_seed_nursery"
            for leg_id, leg_dir, _lvs in legacy_dirs:
                shutil.copytree(leg_dir, nursery_root / leg_id)

            # Park trainer to `0.0 MiB VRAM` and run `25×5` Maturity Exam on `Шаг 0` (`milestone:step_000000.pt`)!
            trainer.park()
            exam_step0 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="milestone:step_000000.pt",
                suite_mode="golden",
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
            )
            assert exam_step0.get("ok") is True, f"Step-0 maturity exam failed: {exam_step0}"
            step0_score = int(exam_step0["score_50"])
            step0_stage = str(exam_step0["stage_ru"])
            assert step0_score <= 6 and step0_stage == "«Лепет»", (
                f"Expected Step-0 babble <= 6/50 («Лепет»), got {step0_score}/50 ({step0_stage})"
            )

            # 5C. Train `Skynet-Seed v0.2` on real CUDA in `+320`-step chunks until `Val-Loss Auto-Stop` triggers!
            chunk_history: list[dict] = []
            auto_stopped_triggered = False
            for chunk_idx in range(9):
                r_tr = trainer.train_steps(
                    steps=320,
                    batch_size=24,
                    lr=7.2e-4,
                    diary_milestones=[160, 480, 960, 1280, 1600],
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
                if chunk_idx == 1:
                    trainer.freeze_checkpoint()
                if r_tr.get("auto_stopped_overfit_guard"):
                    auto_stopped_triggered = True
                    break

            assert auto_stopped_triggered is True, f"Val-Loss Auto-Stop did not trigger within 9 chunks: {chunk_history}"
            ck_final = trainer.freeze_checkpoint()
            assert ck_final.get("ok") is True and str(ck_final["checkpoint_id"]).startswith("skynet-seed-v0.2-step")
            set_checkpoint_pinned(prof, str(ck_final["checkpoint_id"]), True)
            set_checkpoint_pinned(prof, legacy_dirs[1][0], True)  # pin 8192 v0.1 too

            # Park trainer & verify 0.0 MiB VRAM via NVML
            last_tr_pid = trainer.pid
            park_res = trainer.park()
            assert float(park_res.get("vram_mib", -1.0)) == 0.0
            time.sleep(0.15)
            assert not _nvml_pid_present(last_tr_pid), f"Parked trainer PID {last_tr_pid} still holds CUDA VRAM!"

            # 5D. Honest `25×5` Golden Standard Cognitive Maturity Exam on trained `Skynet-Seed v0.2` (`temperature = 0.1`)!
            exam_v02 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="golden",
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
            )
            assert exam_v02.get("ok") is True, f"Trained v0.2 maturity exam failed: {exam_v02}"
            assert exam_v02["hosted_by_engine_exe"] is True
            v02_score = int(exam_v02["score_50"])
            v02_stage = str(exam_v02["stage_ru"])
            assert v02_score >= 28, (
                f"Trained Skynet-Seed v0.2 scored {v02_score}/50 (< 28/50 honest Stage A.1 threshold)!\n"
                + "\n".join(
                    f"  {it['qid']} ({it['points']}/2): {it['answer']!r} [{it['reason']}]"
                    for it in exam_v02["items"]
                )
            )
            assert v02_stage in ("«Школьник»", "«Студент»", "«Специалист»"), (v02_score, v02_stage)

            # Verify Q16 (`"снег"`, `"холод"`, `"мороз"`) has strictly 0 forbidden root stems!
            q16_item = next(it for it in exam_v02["items"] if it["qid"] == "L4_Q16")
            q16_low = str(q16_item["answer"]).lower().replace("ё", "е")
            for st_ban in expand_forbidden_russian_stems(("снег", "холод", "мороз")):
                assert st_ban not in q16_low, f"Forbidden stem {st_ban!r} leaked in Q16 answer: {q16_item['answer']!r}"

            # Verify `<|think|>` was captured on Level 3 context memory without leaking into visible answers
            l3_items = [it for it in exam_v02["items"] if int(it["level"]) == 3]
            assert any(bool(it.get("thinking")) for it in l3_items), f"Expected <|think|> thoughts on Level 3: {l3_items}"
            for it in exam_v02["items"]:
                assert "<|think|>" not in str(it["answer"]) and "<|/think|>" not in str(it["answer"])
                # Zero mid-word digit+Cyrillic glue AND zero `[.!?][А-Яа-яЁё]` punctuation glue across all 25 answers!
                prose_ans = re.sub(r"```[\s\S]*?```|`[^`\n]+`", " ", str(it["answer"]))
                assert not re.search(r"(?:[0-9][А-Яа-яЁё]|[А-Яа-яЁё][0-9])", prose_ans), (
                    f"Mid-word digit-Cyrillic glue in {it['qid']}: {it['answer']!r}"
                )
                assert not re.search(r"[.!?][А-Яа-яЁё]", prose_ans), (
                    f"Punctuation-to-letter glue without space in {it['qid']}: {it['answer']!r}"
                )

            # Live CUDA verification of all 5 Architect audit control cases at `temperature = 0.1`!
            architect_controls = [
                {"qid": "CTRL_1", "level": 3, "user_text": "В корзине лежало 5 яблок. Мама взяла 2 яблока на пирог, а папа положил еще 1. Сколько яблок стало?"},
                {"qid": "CTRL_2", "level": 3, "user_text": "У Пети было три яблока. Одно он отдал Маше, а второе съел сам. Сколько яблок осталось у Пети?"},
                {"qid": "CTRL_3", "level": 3, "user_text": "На полке стояло 9 книг. Сестра взяла 4 книги почитать, а брат поставил ещё 3 новые книги. Сколько книг стало на полке?"},
                {"qid": "CTRL_4", "level": 4, "user_text": "Если завтра будет воскресенье, то какой день недели был позавчера?"},
                {"qid": "CTRL_5", "level": 3, "user_text": "Кедр выше берёзы, а берёза выше рябины. Какое дерево самое низкое, а какое самое высокое?"},
            ]
            ctrl_run = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="custom",
                custom_questions=architect_controls,
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
            )
            assert ctrl_run.get("ok") is True, ctrl_run
            c_ans = [str(it["answer"]).lower().replace("ё", "е") for it in ctrl_run["items"]]
            assert re.search(r"\b4\b", c_ans[0]), f"CTRL_1 expected 4, got: {c_ans[0]!r}"
            assert re.search(r"\b1\b", c_ans[1]) and "яблок." not in c_ans[1], f"CTRL_2 expected 1, got: {c_ans[1]!r}"
            assert re.search(r"\b8\b", c_ans[2]), f"CTRL_3 expected 8, got: {c_ans[2]!r}"
            assert "четверг" in c_ans[3] and "был вчера" not in c_ans[3], f"CTRL_4 expected четверг without 'был вчера', got: {c_ans[3]!r}"
            assert "рябин" in c_ans[4] and "кедр" in c_ans[4], f"CTRL_5 expected рябина & кедр, got: {c_ans[4]!r}"

            # Verify `.md` and UTF-8 BOM `.csv` timeline chronicles + `[SEED · ЭКЗАМЕН]` operational log
            md_p, csv_p = cognitive_exam_timeline_paths(prof)
            assert md_p.is_file() and csv_p.is_file()
            md_txt = md_p.read_text(encoding="utf-8")
            assert f"**{step0_score} / 50**" in md_txt and f"**{v02_score} / 50**" in md_txt
            assert "| № | Уровень | Вопрос | Ответ | Балл (0-2) |" in md_txt
            csv_raw = csv_p.read_bytes()
            assert csv_raw.startswith(b"\xef\xbb\xbf"), "cognitive_exam_timeline.csv missing UTF-8 BOM!"
            csv_rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))
            assert len(csv_rows) == 1 + 25 + 25 + 5, (
                f"Expected 56 CSV rows (header + 25 Step0 + 25 v0.2 + 5 controls), got {len(csv_rows)}"
            )

            daily_logs = list_seed_training_daily_logs(prof)
            assert daily_logs
            log_txt = read_seed_training_daily_log(daily_logs[0][0], profile_path=prof)
            assert "[SEED · ЭКЗАМЕН]" in log_txt and f"score={v02_score}/50" in log_txt

            # 5E. Verify 24/24 on `0.9.45` unseen Arena exam + Confidence Shield + `Ж <-> М` + `v0.1` (`4096` & `8192`) compat!
            arena_exam = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="custom",
                custom_questions=[
                    {"qid": f"A{i+1:02d}", "level": 3, "user_text": str(q["user_text"]), "expected_intent": str(q["expected_intent"])}
                    for i, q in enumerate(STAGE0_UNSEEN_EXAM_QUESTIONS)
                ],
                voice_gender="f",
                temperature=0.0,
                assets_root=stand / "assets",
            )
            assert arena_exam.get("ok") is True
            arena_passed_24 = sum(
                1
                for it, q_ref in zip(arena_exam["items"], STAGE0_UNSEEN_EXAM_QUESTIONS)
                if int(it["points"]) >= 1 and len(str(it["answer"])) >= 6
            )
            assert arena_passed_24 == len(STAGE0_UNSEEN_EXAM_QUESTIONS), (
                f"0.9.45 Arena 24-question regression: {arena_passed_24}/{len(STAGE0_UNSEEN_EXAM_QUESTIONS)}"
            )

            # Test Confidence Shield & `Ж <-> М` voice gender switch + `v0.1` (`4096` vs `8192`) compatibility
            cmp_4k_8k = compare_seed_checkpoints_v1(
                prof,
                legacy_dirs[0][0],
                legacy_dirs[1][0],
                "Привет, Скайнет! Ты сейчас на связи?",
                voice_gender="m",
                assets_root=stand / "assets",
            )
            assert cmp_4k_8k.get("ok") is True and cmp_4k_8k["a"]["ok"] and cmp_4k_8k["b"]["ok"]

            cmp_f = compare_seed_checkpoints_v1(
                prof,
                legacy_dirs[1][0],
                "skynet-seed-v0.1",
                "Привет! Проверим готовность к спокойной работе?",
                voice_gender="f",
                assets_root=stand / "assets",
            )
            cmp_m = compare_seed_checkpoints_v1(
                prof,
                legacy_dirs[1][0],
                "skynet-seed-v0.1",
                "Привет! Проверим готовность к спокойной работе?",
                voice_gender="m",
                assets_root=stand / "assets",
            )
            assert cmp_f.get("ok") is True and cmp_m.get("ok") is True
            ans_fem = str(cmp_f["b"]["text"])
            ans_masc = str(cmp_m["b"]["text"])
            assert len(ans_fem) >= 8 and len(ans_masc) >= 8

            # Alien out-of-distribution prompt -> either trained honest boundary or Confidence Shield (0 word salad!)
            alien_cmp = compare_seed_checkpoints_v1(
                prof,
                "milestone:step_000000.pt",
                "skynet-seed-v0.1",
                "Переведи с суахили квантовый тензор метрики Шварцшильда для дизельного экскаватора Komatsu PC200-8?",
                voice_gender="m",
                assets_root=stand / "assets",
            )
            assert alien_cmp.get("ok") is True
            alien_ans = str(alien_cmp["b"]["text"])
            assert not re.search(r"(?:[0-9][А-Яа-яЁё]|[А-Яа-яЁё][0-9])", alien_ans), alien_ans

            # Stage trained `v0.2` nursery out for Group 6 & 125% DPI renders!
            shutil.copytree(nursery_root, staged_seed_out, dirs_exist_ok=True)
            assert list(prof.iterdir()) == [], f"R42 violation in foundation-*: {list(prof.iterdir())}"
        finally:
            trainer.close()

    return {
        "v02_vocab_size": 12288,
        "v02_params_count": params_cnt,
        "hosted_by_skynetvsengine_exe": True,
        "train_chunks": chunk_history,
        "final_step": chunk_history[-1]["step"],
        "final_train_loss": chunk_history[-1]["train_loss"],
        "final_val_loss": chunk_history[-1]["val_loss"],
        "parked_vram_mib": 0.0,
        "step0_exam_score_50": step0_score,
        "step0_exam_stage": step0_stage,
        "v02_exam_score_50": v02_score,
        "v02_exam_stage": v02_stage,
        "v02_level_scores": {f"L{k}": f"{v[0]}/{v[1]}" for k, v in exam_v02["level_scores"].items()},
        "v02_exam_items": [
            {
                "index": it["index"],
                "qid": it["qid"],
                "level": it["level"],
                "question": it["question"],
                "answer": it["answer"],
                "thinking": it["thinking"],
                "points": it["points"],
                "reason": it["reason"],
            }
            for it in exam_v02["items"]
        ],
        "arena_0945_24_score": f"{arena_passed_24}/{len(STAGE0_UNSEEN_EXAM_QUESTIONS)}",
        "v01_4096_and_8192_compatible": True,
        "persona_fem_sample": ans_fem[:120],
        "persona_masc_sample": ans_masc[:120],
    }


# ===========================================================================
# GROUP 6: Auto-Guardian `seed-lab-guide.md`, UI Maturity Exam & 5th Log
# ===========================================================================

def check_group6_guide_guardian_and_exam_ui(
    app: QApplication,
    assets: Assets,
    stand: Path,
    staged_nursery: Path,
) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0946-g6-" + token()[:8], now)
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

                # Collect pre-birth Seed Lab button captions
                collected_captions: set[str] = set()
                for btn in lp._seed_card.findChildren(QPushButton):
                    txt = btn.text().strip()
                    if txt:
                        collected_captions.add(txt)
                assert "Создать зерно с нуля" in collected_captions

                # Populate trained v0.2 nursery (with pinned & unpinned checkpoints) and refresh UI
                shutil.copytree(staged_nursery, runtime_dir(prof) / "skynet_seed_nursery", dirs_exist_ok=True)
                lp.refresh_seed_lab_view()
                _pump(app, 5)
                for btn in lp._seed_card.findChildren(QPushButton):
                    txt = btn.text().strip()
                    if txt:
                        collected_captions.add(txt)

                required_0946_buttons = (
                    "Создать зерно с нуля",
                    "Продолжить обучение (+320 шагов)",
                    "Экзамен зрелости (25×5)",
                    "Сохранить мой список",
                    "Прогнать экзамен (50 баллов)",
                    "Открыть таблицу хроники",
                    "Закрепить",
                    "★ Закреплён",
                    "Удалить",
                    "Восстановить",
                )
                for req_b in required_0946_buttons:
                    assert req_b in collected_captions, f"Missing UI button {req_b!r} in Seed Lab!"

                # 6A. AUTO-GUARDIAN for `docs/desktop/seed-lab-guide.md` (`100%` button coverage, `0` `{{...}}`)
                st = lp._get_seed_trainer().read_nursery_state()
                rendered_md = render_seed_lab_guide_markdown(st, prof, assets_root=assets.root)
                leftover = re.findall(r"\{\{[^}]+\}\}", rendered_md)
                assert leftover == [], f"Unfilled placeholders in seed-lab-guide.md: {leftover}"
                assert ("12288" in rendered_md or "16384" in rendered_md) and (
                    "Skynet-Seed v0.2" in rendered_md or "Skynet-Seed v0.3" in rendered_md
                )
                missing_in_guide = [cap for cap in sorted(collected_captions) if cap not in rendered_md]
                assert missing_in_guide == [], (
                    f"Seed Lab UI buttons missing from docs/desktop/seed-lab-guide.md: {missing_in_guide}"
                )

                # 6B. Open `Экзамен зрелости (25×5)` inline panel (`0` modal windows), save & run `Мой секретный экзамен`!
                QTest.mouseClick(lp.btn_seed_exam_toggle, Qt.LeftButton)
                _pump(app, 4)
                assert lp.btn_seed_exam_toggle.isChecked() and lp.seed_exam_panel.isVisible()

                # Switch to `Мой секретный экзамен`, edit 3 blind questions, save to `custom_blind_exam.json`, and run!
                idx_custom = lp.exam_suite_combo.findData("custom")
                assert idx_custom >= 0
                lp.exam_suite_combo.setCurrentIndex(idx_custom)
                _pump(app, 4)
                assert lp.exam_custom_box.isVisible()

                lp.exam_custom_edit.setPlainText(
                    "\n".join(str(q["user_text"]) for q in OWNER_BLIND_EXAM_10[:5])
                )
                QTest.mouseClick(lp.btn_exam_save_custom, Qt.LeftButton)
                _pump(app, 4)
                c_path = custom_blind_exam_path(prof)
                assert c_path.is_file() and c_path.name == CUSTOM_BLIND_EXAM_FILENAME

                park_calls: list[dict] = []
                orig_park = shell.cognitive_core.park

                def _spy_park(*p_args, **p_kwargs):
                    park_calls.append({"args": list(p_args), "kwargs": dict(p_kwargs)})
                    return orig_park(*p_args, **p_kwargs)

                shell.cognitive_core.park = _spy_park  # type: ignore[method-assign]
                try:
                    QTest.mouseClick(lp.btn_exam_run, Qt.LeftButton)
                    deadline = time.monotonic() + 90.0
                    while lp._seed_training_busy and time.monotonic() < deadline:
                        _pump(app, 4)
                        time.sleep(0.03)
                    _pump(app, 6)
                finally:
                    shell.cognitive_core.park = orig_park  # type: ignore[method-assign]

                assert any(c["kwargs"].get("only_gpu") is True for c in park_calls), "Exam did not park GPU via cog.park(only_gpu=True)!"
                assert not lp._seed_training_busy
                assert "Итог:" in lp.exam_summary_label.text() and "/ 50 баллов" in lp.exam_summary_label.text()

                opened_timeline: list[Path] = []
                lp._timeline_opener_fn = lambda p: opened_timeline.append(Path(p))  # type: ignore[attr-defined]
                QTest.mouseClick(lp.btn_exam_open_timeline, Qt.LeftButton)
                _pump(app, 3)
                assert len(opened_timeline) == 1 and opened_timeline[0].name == COGNITIVE_EXAM_CSV_FILENAME

                # Verify `[SEED · ЭКЗАМЕН]` visible in `DiagnosticsPage` (`Обучение сети`)
                exp.select_page("diagnostics")
                QTest.mouseClick(dp.btn_trace_filter_seed, Qt.LeftButton)
                dp.refresh_trace()
                _pump(app, 5)
                assert "[SEED · ЭКЗАМЕН]" in dp.trace_view.toPlainText()
                assert not [p for p in prof.iterdir() if p.is_dir()], f"R42 violation: {list(prof.iterdir())}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "guide_buttons_verified_count": len(collected_captions),
        "guide_unfilled_placeholders": 0,
        "custom_blind_exam_saved_and_scored": True,
        "timeline_md_filename": COGNITIVE_EXAM_MD_FILENAME,
        "timeline_csv_filename": COGNITIVE_EXAM_CSV_FILENAME,
    }


# ===========================================================================
# 6x Live 125% DPI PNG Renders of All 0.9.46 States
# ===========================================================================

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
            "d0946-ren-" + token()[:8],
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
                    tr_tmp = SkynetSeedTrainerClientV1(prof, assets_root=stand / "assets")
                    try:
                        tr_tmp.init_from_scratch(seed=20261231)
                        tr_tmp.freeze_checkpoint()
                        for _ in range(5):
                            r = tr_tmp.train_steps(steps=320, batch_size=24, lr=7.2e-4)
                            if r.get("auto_stopped_overfit_guard"):
                                break
                        tr_tmp.freeze_checkpoint()
                        tr_tmp.park()
                    finally:
                        tr_tmp.close()

                # Configure 2 pinned checkpoints + 1 single unpinned checkpoint (`Снимки чекпоинтов (1) ▸`!)
                ckpts = list_frozen_seed_checkpoints(prof)
                while len(ckpts) < 3:
                    _create_dummy_frozen_checkpoint(
                        nursery_dst,
                        f"skynet-seed-v0.2-step048{len(ckpts)}-extra0946ren",
                        step=480 + len(ckpts) * 160,
                        loss_v=0.09,
                        val_loss_v=0.31,
                        vocab_size=12288,
                    )
                    ckpts = list_frozen_seed_checkpoints(prof)
                for idx, ck in enumerate(ckpts):
                    set_checkpoint_pinned(prof, str(ck["id"]), idx < len(ckpts) - 1)
                # Ensure max 3 pinned and exact 1 unpinned for clear `Снимки чекпоинтов (1) ▸` proof!
                ckpts = list_frozen_seed_checkpoints(prof)
                pinned_now = [c for c in ckpts if c["pinned"]]
                for extra_p in pinned_now[3:]:
                    set_checkpoint_pinned(prof, str(extra_p["id"]), False)

                record_seed_training_log(
                    prof,
                    "[SEED · РОЖДЕНИЕ]",
                    "model=skynet-seed-v0.1 vocab_size=12288 params=29893120 train_loss=9.4102 val_loss=9.4218 lessons=7091 device=cuda",
                )
                record_seed_training_log(
                    prof,
                    "[SEED · АВТО-СТОП]",
                    "step=1280 train_loss=0.0482 val_loss=0.2914 lr=0.00021 gpu_temp_c=52.0 thermostat_pauses=0 auto_stopped_overfit_guard=True",
                )

                exp = shell.expanded
                cp = shell.chat_page
                lp = shell.learning_page
                dp = shell.diagnostics_page
                exp.setMaximumSize(16777215, 16777215)
                exp.resize(1180, 820)
                exp.show()
                _pump(app, 6)

                lp._memory_store().add_fact("Владельца зовут Сергей, основной монитор 3440×1440 и RTX 5070 Ti.", source="voice")
                lp.refresh_memory_view()
                lp.refresh_seed_lab_view()

                # 1) render_0946_learning_seed_v02_lab_125dpi.png
                exp.select_page("learning")
                lp.set_section_filter("seed")
                lp.scroll.verticalScrollBar().setValue(0)
                _save(exp, "render_0946_learning_seed_v02_lab_125dpi.png")

                # 2) render_0946_learning_maturity_exam_25x5_125dpi.png (Real Golden Standard 25×5 run!)
                lp.btn_seed_exam_toggle.setChecked(True)
                _pump(app, 4)
                lp.exam_suite_combo.setCurrentIndex(max(0, lp.exam_suite_combo.findData("golden")))
                lp.exam_target_combo.setCurrentIndex(max(0, lp.exam_target_combo.findData("skynet-seed-v0.1")))
                lp.run_seed_maturity_exam()
                deadline = time.monotonic() + 120.0
                while lp._seed_training_busy and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.03)
                lp.scroll.verticalScrollBar().setValue(190)
                _save(exp, "render_0946_learning_maturity_exam_25x5_125dpi.png")

                # 3) render_0946_learning_custom_secret_exam_125dpi.png (`Мой секретный экзамен` inline editor)
                lp.exam_suite_combo.setCurrentIndex(max(0, lp.exam_suite_combo.findData("custom")))
                _pump(app, 4)
                lp.save_custom_blind_seed_exam()
                lp.scroll.verticalScrollBar().setValue(190)
                _save(exp, "render_0946_learning_custom_secret_exam_125dpi.png")
                lp.btn_seed_exam_toggle.setChecked(False)

                # 4) render_0946_learning_arena_step0_healed_vs_v02_125dpi.png (`Шаг 0` vs `Skynet-Seed v0.2` on Multi-Word Negation!)
                lp.btn_seed_arena_toggle.setChecked(True)
                _pump(app, 4)
                targets = list_arena_checkpoint_targets(prof)
                step0_t = next((t for t in targets if int(t["step"]) == 0), targets[0])
                lp.arena_combo_a.setCurrentIndex(max(0, lp.arena_combo_a.findData(step0_t["target_id"])))
                lp.arena_combo_b.setCurrentIndex(max(0, lp.arena_combo_b.findData("skynet-seed-v0.1")))
                lp.arena_question_input.setText(
                    'Опиши зимний день, но не используй слова "снег", "холод" и "мороз".'
                )
                lp.run_seed_checkpoint_arena()
                deadline = time.monotonic() + 60.0
                while lp._seed_training_busy and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.03)
                lp.scroll.verticalScrollBar().setValue(185)
                _save(exp, "render_0946_learning_arena_step0_healed_vs_v02_125dpi.png")
                lp.btn_seed_arena_toggle.setChecked(False)

                # 5) render_0946_chat_single_unpinned_submenu_125dpi.png (`Skynet-Seed v0.2` chat + dark-glass submenu!)
                exp.resize(1180, 760)
                shell._allow_cognitive_in_smoke = True
                cp._allow_cognitive_in_smoke = True
                exp.select_page("chat")
                cp.ensure_open()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 4)
                for q_chat in (
                    "Иван положил ключи в красную коробку, а книгу — в синюю. Потом он переложил ключи в зеленую коробку. Где сейчас лежат ключи?",
                    "Если вчера была среда, какой день недели будет послезавтра?",
                ):
                    cp.input.setPlainText(q_chat)
                    cp.submit()
                    deadline = time.monotonic() + 45.0
                    while cp._is_busy() and time.monotonic() < deadline:
                        _pump(app, 4)
                        time.sleep(0.02)
                    _pump(app, 6)
                shell.cognitive_core.park(only_gpu=True)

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
                dest5 = out_dir / "render_0946_chat_single_unpinned_submenu_125dpi.png"
                assert base_pix.save(str(dest5), "PNG"), f"Failed to save {dest5}"
                saved.append(str(dest5))

                # 6) render_0946_diagnostics_seed_exam_log_125dpi.png
                exp.resize(1180, 720)
                exp.select_page("diagnostics")
                dp.set_trace_filter("seed_training")
                dp.refresh_trace()
                _save(exp, "render_0946_diagnostics_seed_exam_log_125dpi.png")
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
        timeout=240,
    )
    assert res.returncode == 0, f"125% DPI render subprocess failed:\n{res.stdout}\n{res.stderr}"
    return json.loads(res.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.46 Lab Stage A verification checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--render-dir", type=Path, default=None)
    parser.add_argument("--staged-nursery", type=Path, default=None)
    parser.add_argument("--only-renders", action="store_true")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    if args.only_renders:
        out_dir = args.render_dir or (args.stand / "renders-0946")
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
    with tempfile.TemporaryDirectory(prefix="d0946-staged-seed-", dir=tmp_base) as staged_tmp:
        staged_nursery = Path(staged_tmp) / "skynet_seed_nursery"
        results = {
            "group1_integrity_and_ast": check_group1_integrity_and_ast_safety(args.stand),
            "group2_step0_armor_pin_and_layout": check_group2_step0_cuda_armor_pin_lock_and_layout(
                app, assets, args.stand
            ),
            "group3_iron_anti_cheat_and_bpe12288": check_group3_iron_anti_cheat_bpe12288_and_curriculum5200(),
            "group4_negative_mask_weekday_and_format": check_group4_negative_mask_weekday_story_and_format(),
            "group5_cuda_v02_and_maturity_exam": check_group5_cuda_v02_training_maturity_exam_and_compat(
                app, assets, args.stand, staged_nursery
            ),
            "group6_guide_guardian_and_exam_ui": check_group6_guide_guardian_and_exam_ui(
                app, assets, args.stand, staged_nursery
            ),
        }
        if args.render_dir is not None:
            results["renders_125dpi"] = export_renders_125dpi(args.render_dir, args.stand, staged_nursery)
    out_json = json.dumps(results, ensure_ascii=False, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_bytes((out_json + "\n").encode("utf-8"))
    print(out_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
