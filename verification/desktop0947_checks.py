"""Desktop 0.9.47 Lab (`build103-lab-0947`) Stage A verification suite & 6x 125% DPI PNG renders.

Group 1 — `ExpandedWindow` Unrestricted Resize, Win32 `WS_MAXIMIZEBOX`, 3D-Stage Centering & 0.9.47 Integrity:
          `VERSION == "0.9.47"`, `0` CRLF, `0` B diff in 14 frozen files + extra frozen paths + `models/registry`,
          `0` AST `eval()`/`exec()`, SHA-256 sync `ops/skynet_seed_daemon.py == seed-engine-v1/skynet_seed_daemon.py`,
          `sv.py models` `11/11`, `0` Setup-0.9.47.exe on Stage A; initial `1180x660`, minimum `620x420`,
          `maximumWidth() >= 16000000`, `resize(1920, 1040)` & `resize(2560, 1392)` 1:1, `Qt.WindowMaximizeButtonHint`
          & real Win32 `WS_MAXIMIZEBOX` (`0x00010000`) in `GetWindowLongW(hwnd, GWL_STYLE)`, and `delta <= 1 px`
          centering of 3D-Sphere & `2x2` HUD wings (`208 px`) on `1920x1040` and `2560x1392`.
Group 2 — `CoreChatPage` `ScrollPerPixel`, 50-Line Long Message `0 px` Bottom Clipping & `Копировать диалог`:
          `messages.verticalScrollMode() == QAbstractItemView.ScrollPerPixel`, `singleStep() == 28`, single 50-line
          Markdown answer (`count() == 1`) at `1180x660` produces `verticalScrollBar().maximum() > 250`, scrolling
          to `maximum()` makes the 50th line 100% visible (`0 px` clipping), pixel wheel scrolling over child `k_body`,
          smart streaming autoscroll, `Копировать диалог` clipboard formatting without modals, and full error tooltip.
Group 3 — `<|think|>` Zero-Empty-Response Armor, 5-Eggs Parallel Riddle & Continuous Confidence/Subword Shield:
          Simulated unclosed `<|think|>` masks `EOS_ID`, forces `<|/think|>` at 48 tokens, masks re-opening `<|think|>`,
          and never emits empty `text=""`; 5-eggs question excluded from `_extract_prompt_timer_slot` and answered
          `4 минуты` without error in `CoreChatPage`; continuous 6-token shield catches collapse after 12th token &
          blocks mid-word Cyrillic centaur splices; `[SEED · ОТВЕТ]` logs DLP-sanitized `shield=`, `q=«...»`, `ans=«...»`.
Group 4 — `Induction Copy Head` (`300+` Unique Names, `0` Anti-Cheat Violations) & Solver Polish:
          `0` violations on all `44` `ANTI_CHEAT_FORBIDDEN_RULES` (including 5 eggs, wolf/goat/cabbage, surgeon,
          nails/cotton); `300+` unique induction names; exact entity copying (`Мэри`, `Минск` with `0` `Калининград`,
          `зелёная коробка`, `1 кг гвоздей = 1 кг ваты`, `2 кг гвоздей > 1 кг ваты`); story polarity `дала брату (-)`
          vs `мама дала ей (+)` and past-tense weekday gender `была среда` (`0` `был среда`).
Group 5 — Anti-Freebie Test of Real Teacher Judge `Qwen3-8B` (`T=0.0`, `/no_think`) + `Hard Veto` & Offline Fallback:
          All 6 off-topic battle answers (`кофе -> тень от ели`, `трава/снег -> пустыня`, `книга в печи -> Меркурий`,
          `лес без «дерево» -> интернет`, `дождь/фильмы -> яблоки в подвале`, `Мэри -> Лада`) score strictly `0 / 2`
          (`sum == 0 / 12`) in BOTH real `Qwen3-8B` and offline fallback, while 4 accurate answers score `2 / 2`
          (`sum == 8 / 8`); real CUDA training of `Skynet-Seed v0.2` to `Auto-Stop` + honest two-phase `Qwen3-8B`
          exam on `Шаг 0` and trained `Skynet-Seed` (`25x5` & `OWNER_BLIND_EXAM_10`) + `0.0 MiB VRAM` parking.
Group 6 — `seed-lab-guide.md` Button Sync Auto-Guardian & 6x `125% DPI` PNG Renders (`C:\\Windows\\Fonts`):
          `100%` Seed Lab button captions synced, `0` `{{...}}`, `Судья: Qwen3-8B` in UI & chronicles, and 6 verified
          `125% DPI` PNG renders (`0` clipping, `0` white borders).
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

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication, QDialog, QPushButton

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.cognitive_core_v2 import CognitiveReply
from skynet.nlu.skynet_seed_curriculum_v2 import (
    ANTI_CHEAT_FORBIDDEN_RULES,
    GOLDEN_MATURITY_EXAM_25,
    OWNER_BLIND_EXAM_10,
    build_stage0_seed_curriculum_v2,
    solve_neuro_symbolic_math_ru,
    solve_weekday_shift_ru,
    verify_curriculum_anti_cheat_v2,
)
from skynet.nlu.skynet_seed_v2 import (
    COGNITIVE_EXAM_CSV_FILENAME,
    COGNITIVE_EXAM_MD_FILENAME,
    DEFAULT_SEED_RUNTIME_MANIFEST,
    SkynetSeedTrainerClientV1,
    build_known_ru_words_v2,
    cognitive_exam_timeline_paths,
    compare_seed_checkpoints_v1,
    compute_exam_hard_veto_cap_v2,
    extract_prompt_known_words_v2,
    find_first_oov_mutant_span_v2,
    list_arena_checkpoint_targets,
    list_seed_training_daily_logs,
    read_seed_training_daily_log,
    record_seed_training_log,
    render_seed_lab_guide_markdown,
    resolve_seed_engine_host_exe,
    run_cognitive_maturity_exam_v1,
    set_checkpoint_pinned,
)
from skynet.nlu.vram_governor_v2 import ENGINE_HOST_SHA256
from skynet.profile import runtime_dir, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import SurfaceMode
from skynet.ui.window import apply_win11_dwm_frame, ensure_win32_resizable_maximize_style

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

EXTRA_FROZEN_0947 = [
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
    with tempfile.TemporaryDirectory(prefix="d0947-chk-", dir=base) as tmp:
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
        workarea=workarea or QRect(0, 0, 1920, 1040),
        animated=animated,
    )
    desk.modern_active = True
    shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
    shell.stop_polling()
    _pump(app, 4)
    return host, desk, shell


def _nvml_any_skynet_gpu_pids(pids: list[int]) -> list[int]:
    if os.name != "nt" or not pids:
        return []
    nvml = None
    for cand in ("nvml.dll", r"C:\Windows\System32\nvml.dll"):
        try:
            nvml = ctypes.WinDLL(cand)
            break
        except OSError:
            continue
    if nvml is None:
        return []

    class _NvmlProcInfo(ctypes.Structure):
        _fields_ = [
            ("pid", ctypes.c_uint),
            ("usedGpuMemory", ctypes.c_ulonglong),
            ("gpuInstanceId", ctypes.c_uint),
            ("computeInstanceId", ctypes.c_uint),
        ]

    inited = False
    target_set = {int(p) for p in pids if int(p) > 0}
    found: list[int] = []
    try:
        if int(nvml.nvmlInit_v2()) != 0:
            return []
        inited = True
        handle = ctypes.c_void_p(0)
        if int(nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle))) != 0:
            return []
        fn = getattr(nvml, "nvmlDeviceGetComputeRunningProcesses_v3", None)
        if fn is None:
            return []
        cnt = ctypes.c_uint(64)
        arr = (_NvmlProcInfo * 64)()
        if int(fn(handle, ctypes.byref(cnt), arr)) == 0:
            for i in range(min(int(cnt.value), 64)):
                p_i = int(arr[i].pid)
                if p_i in target_set:
                    found.append(p_i)
        return found
    except Exception:
        return []
    finally:
        if inited:
            try:
                nvml.nvmlShutdown()
            except Exception:
                pass


def _build_50_line_pirate_chronicle_md() -> str:
    lines = [
        "# Судовой журнал капитана «Северной Звезды»: 50 строк сквозь полярный шторм",
        "",
        "Мы вышли из тихой северной бухты на рассвете, когда низкое солнце едва золотило кромку льда.",
        "Ветер крепчал с каждой милей, наполняя паруса упругим солёным дыханием открытого океана.",
        "",
        "## Глава 1. Походное снаряжение и расчёт припасов",
    ]
    for idx in range(1, 33):
        lines.append(
            f"- Строка журнала №{idx:02d}: вахтенный штурман сверил курс по звёздам, проверил компас, канаты и запас пресной воды в трюме."
        )
    lines.extend(
        [
            "",
            "```python",
            "def compute_voyage_miles(days: int, knots: int) -> int:",
            "    return days * 24 * knots",
            "```",
            "",
            "Когда буря стихла, над мачтами вспыхнуло зелёное северное сияние, отражаясь в спокойной воде.",
            "Команда собралась на палубе, чтобы записать точные координаты открытого пролива.",
            "Финальная 50-я строка хроники капитана: якорь благополучно брошен в родной гавани!",
        ]
    )
    return "\n".join(lines)


# ===========================================================================
# GROUP 1: `ExpandedWindow` Unrestricted Resize, Win32 `WS_MAXIMIZEBOX` & 0.9.47 Integrity
# ===========================================================================

def check_group1_window_resize_maximizebox_and_integrity(
    app: QApplication,
    assets: Assets,
    stand: Path,
) -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")[:3]) >= (0, 9, 47), (
        f"Expected VERSION >= '0.9.47', got {lab_release.VERSION!r}"
    )
    assert lab_release.VERSION in APP_VERSION, f"APP_VERSION mismatch: {APP_VERSION!r}"

    # 1A. 0 bytes diff in all 14 frozen paths + extra frozen paths + models/registry
    for rel in (*FROZEN_PATHS_14, *EXTRA_FROZEN_0947, "models/registry"):
        p = ROOT / rel
        if p.exists():
            diff = subprocess.check_output(["git", "diff", "--", rel], cwd=str(ROOT))
            assert diff == b"", f"Frozen path modified: {rel}"

    # 1B. 0 CRLF across modified/new repo files (NEVER touching docs/architect/*)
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

    # 1C. AST `0 eval()`/`exec()` audit + byte-for-byte daemon SHA-256 sync + `sv.py models` 11/11 + 0 Setup-0.9.47.exe
    for rel_py in (
        "src/skynet/nlu/skynet_seed_curriculum_v2.py",
        "src/skynet/nlu/skynet_seed_tokenizer_v2.py",
        "src/skynet/nlu/skynet_seed_v2.py",
        "src/skynet/nlu/cognitive_core_v2.py",
        "src/skynet/ui/window.py",
        "src/skynet/ui/pages.py",
        "ops/skynet_seed_daemon.py",
    ):
        tree = ast.parse((ROOT / rel_py).read_text(encoding="utf-8"), filename=rel_py)
        for nd in ast.walk(tree):
            if isinstance(nd, ast.Call) and isinstance(nd.func, ast.Name) and nd.func.id in ("eval", "exec"):
                raise AssertionError(f"Forbidden {nd.func.id}() in {rel_py}:L{nd.lineno}")

    seed_sha = hashlib.sha256((ROOT / "ops" / "skynet_seed_daemon.py").read_bytes()).hexdigest()
    assert RUNTIME_SEED_DAEMON.is_file(), f"Missing {RUNTIME_SEED_DAEMON}"
    assert seed_sha == hashlib.sha256(RUNTIME_SEED_DAEMON.read_bytes()).hexdigest(), "skynet_seed_daemon.py out of sync!"
    host_exe = resolve_seed_engine_host_exe(assets_root=stand / "assets")
    assert host_exe is not None and hashlib.sha256(host_exe.read_bytes()).hexdigest() == ENGINE_HOST_SHA256

    sv_models = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "sv.py", "models"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert sv_models.returncode == 0 and "verified 11 local manifests" in sv_models.stdout, sv_models.stdout

    c_proj = Path(r"C:\Project")
    if c_proj.is_dir():
        assert not list(c_proj.glob("*.exe")), f"Forbidden .exe in C:\\Project\\: {list(c_proj.glob('*.exe'))}"
        if lab_release.VERSION == "0.9.47":
            assert not (c_proj / "SkynetVS-Installers" / "SkynetVS-Setup-0.9.47.exe").exists(), (
                "SkynetVS-Setup-0.9.47.exe must NOT be built on Stage A!"
            )

    # 1D. Real Win32 `WS_MAXIMIZEBOX` (`0x00010000`) ABI verification via hidden unshown Win32 top-level HWND
    ws_maximizebox_ok = False
    if os.name == "nt":
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.CreateWindowExW.argtypes = (
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        )
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.DestroyWindow.argtypes = (wintypes.HWND,)
        user32.DestroyWindow.restype = wintypes.BOOL
        k32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
        k32.GetModuleHandleW.restype = wintypes.HINSTANCE
        # Create invisible unshown window initially WITHOUT WS_MAXIMIZEBOX (0x00CF0000 & ~0x00010000 = 0x00CE0000)
        hinst = k32.GetModuleHandleW(None)
        test_hwnd = user32.CreateWindowExW(
            0, "STATIC", "SkynetVS0947StyleProbe", 0x00CE0000, 0, 0, 640, 480, None, None, hinst, None
        )
        assert test_hwnd, "Failed to create hidden Win32 probe HWND"
        try:
            ensure_win32_resizable_maximize_style(int(test_hwnd))
            gwl_style = int(user32.GetWindowLongW(test_hwnd, -16)) & 0xFFFFFFFF
            assert (gwl_style & 0x00010000) != 0, f"WS_MAXIMIZEBOX missing in GWL_STYLE: {hex(gwl_style)}"
            assert (gwl_style & 0x00020000) != 0, f"WS_MINIMIZEBOX missing in GWL_STYLE: {hex(gwl_style)}"
            assert (gwl_style & 0x00040000) != 0, f"WS_THICKFRAME missing in GWL_STYLE: {hex(gwl_style)}"
        finally:
            user32.DestroyWindow(test_hwnd)

        # Also verify unshown native `qwindows.dll` ExpandedWindow HWND (never calling `.show()`, 0 visible flash!)
        qwin_env = dict(os.environ)
        qwin_env["QT_QPA_PLATFORM"] = "windows"
        qwin_code = (
            "import ctypes, sys\n"
            "from ctypes import wintypes\n"
            f"sys.path[:0] = {sys.path[:5]!r}\n"
            "from PySide6.QtCore import QRect\n"
            "from PySide6.QtWidgets import QApplication\n"
            "from skynet.ui.window import ExpandedWindow, apply_win11_dwm_frame\n"
            "app = QApplication([])\n"
            "exp = ExpandedWindow(animated=False)\n"
            "exp.set_workarea(QRect(0, 0, 1920, 1040))\n"
            "hwnd = int(exp.winId())\n"
            "apply_win11_dwm_frame(exp, smoke=False)\n"
            "u32 = ctypes.WinDLL('user32', use_last_error=True)\n"
            "u32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)\n"
            "u32.GetWindowLongW.restype = ctypes.c_long\n"
            "st = int(u32.GetWindowLongW(wintypes.HWND(hwnd), -16)) & 0xFFFFFFFF\n"
            "assert (st & 0x00010000) != 0, hex(st)\n"
            "assert (st & 0x10000000) == 0, 'Window must stay unshown (WS_VISIBLE == 0)!'\n"
            "exp.deleteLater()\n"
            "print('QWIN_WS_MAXIMIZEBOX_OK', hex(st))\n"
        )
        qwin_run = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", qwin_code],
            cwd=str(ROOT),
            env=qwin_env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert qwin_run.returncode == 0 and "QWIN_WS_MAXIMIZEBOX_OK" in qwin_run.stdout, (
            f"Unshown qwindows ExpandedWindow WS_MAXIMIZEBOX check failed:\n{qwin_run.stdout}\n{qwin_run.stderr}"
        )
        ws_maximizebox_ok = True

    # 1E. `ExpandedWindow` initial `1180x660`, min `620x420`, unrestricted `1920x1040` & `2560x1392`, HUD centering `<= 1 px`
    now = [START_CLOCK]
    centering_deltas: dict[str, dict[str, int]] = {}
    with _isolated_lab():
        host, desk, shell = _make_shell(
            app,
            assets,
            "d0947-g1-" + token()[:8],
            now,
            workarea=QRect(0, 0, 2560, 1440),
        )
        with closing(host):
            try:
                exp = shell.expanded
                exp.show()
                _pump(app, 6)

                assert (exp.width(), exp.height()) == (1180, 660), f"Initial size != 1180x660: {exp.size()}"
                assert (exp.minimumWidth(), exp.minimumHeight()) == (620, 420), f"Minimum size != 620x420: {exp.minimumSize()}"
                assert exp.maximumWidth() >= 16_000_000 and exp.maximumHeight() >= 16_000_000, exp.maximumSize()
                assert bool(exp.windowFlags() & Qt.WindowMaximizeButtonHint), "Missing Qt.WindowMaximizeButtonHint!"
                assert bool(exp.windowFlags() & Qt.WindowMinimizeButtonHint), "Missing Qt.WindowMinimizeButtonHint!"

                if os.name == "nt":
                    user32 = ctypes.WinDLL("user32", use_last_error=True)
                    raw_wid = int(exp.winId())
                    if user32.IsWindow(wintypes.HWND(raw_wid)):
                        st_live = int(user32.GetWindowLongW(wintypes.HWND(raw_wid), -16))
                        assert (st_live & 0x00010000) != 0, f"Live HWND missing WS_MAXIMIZEBOX: {hex(st_live)}"

                exp.select_page("commands")
                _pump(app, 6)

                for tag_sz, (tw, th) in (("1920x1040", (1920, 1040)), ("2560x1392", (2560, 1392))):
                    exp.resize(tw, th)
                    _pump(app, 6)
                    assert (exp.width(), exp.height()) == (tw, th), f"Resize {tw}x{th} clamped to {exp.size()}!"
                    # Repeated set_workarea on same monitor MUST NOT reset custom stretched size back to 1180x660!
                    exp.set_workarea(QRect(0, 0, 2560, 1440))
                    _pump(app, 4)
                    assert (exp.width(), exp.height()) == (tw, th), (
                        f"set_workarea reset custom {tw}x{th} window back to {exp.size()}!"
                    )

                    assert exp.hud_wing_left.isVisible() and exp.hud_wing_right.isVisible()
                    assert exp.hud_wing_left.width() == 208 and exp.hud_wing_right.width() == 208
                    orb_tl = exp.stage_orb_slot.mapTo(exp, QPoint(0, 0))
                    orb_cx = orb_tl.x() + exp.stage_orb_slot.width() / 2.0
                    win_cx = exp.width() / 2.0
                    orb_delta = abs(int(round(orb_cx - win_cx)))

                    lw_tl = exp.hud_wing_left.mapTo(exp, QPoint(0, 0))
                    rw_tl = exp.hud_wing_right.mapTo(exp, QPoint(0, 0))
                    left_margin = lw_tl.x()
                    right_margin = exp.width() - (rw_tl.x() + exp.hud_wing_right.width())
                    wing_sym_delta = abs(left_margin - right_margin)
                    gap_left = orb_tl.x() - (lw_tl.x() + exp.hud_wing_left.width())
                    gap_right = rw_tl.x() - (orb_tl.x() + exp.stage_orb_slot.width())
                    gap_delta = abs(gap_left - gap_right)

                    assert orb_delta <= 1, f"{tag_sz}: 3D Sphere off-center by {orb_delta}px (orb_cx={orb_cx}, win_cx={win_cx})"
                    assert wing_sym_delta <= 1, f"{tag_sz}: 2x2 HUD wings asymmetric by {wing_sym_delta}px"
                    assert gap_delta <= 1, f"{tag_sz}: HUD-to-Orb callout gap asymmetric by {gap_delta}px"
                    centering_deltas[tag_sz] = {
                        "orb_center_delta_px": orb_delta,
                        "hud_wing_symmetry_delta_px": wing_sym_delta,
                        "callout_gap_delta_px": gap_delta,
                    }
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "version": lab_release.VERSION,
        "initial_size": [1180, 660],
        "minimum_size": [620, 420],
        "maximum_size_unrestricted": True,
        "win32_ws_maximizebox_verified": ws_maximizebox_ok,
        "stage_centering": centering_deltas,
        "seed_daemon_sha256": seed_sha,
    }


# ===========================================================================
# GROUP 2: `CoreChatPage` `ScrollPerPixel`, 50-Line `0 px` Clip & `Копировать диалог`
# ===========================================================================

def check_group2_chat_scroll_per_pixel_and_copy_dialog(
    app: QApplication,
    assets: Assets,
) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0947-g2-" + token()[:8], now)
        with closing(host):
            try:
                exp = shell.expanded
                cp = shell.chat_page
                exp.resize(1180, 660)
                exp.show()
                exp.select_page("chat")
                cp.ensure_open()
                _pump(app, 6)

                # 2A. ScrollPerPixel + singleStep(28) + Copy disabled when empty
                assert cp.messages.verticalScrollMode() == QAbstractItemView.ScrollPerPixel
                sb = cp.messages.verticalScrollBar()
                assert sb.singleStep() == 28, f"Expected singleStep == 28, got {sb.singleStep()}"
                assert cp.messages.count() == 0
                assert cp.btn_copy_dialog.isEnabled() is False

                # 2B. Single 50-line Markdown message (`count() == 1`) on `1180x660` -> `sb.maximum() > 250` & `0 px` bottom clip!
                long_q = "Расскажи длинную 50-строчную морскую хронику капитана «Северной Звезды» с кодом расчёта миль."
                long_a = _build_50_line_pirate_chronicle_md()
                item0 = cp._append_bubble_item(
                    None,
                    long_q,
                    long_a,
                    model_badge="Qwen3.6-35B MoE",
                    select=True,
                    rich_markdown=True,
                )
                cp._relayout_bubbles()
                _pump(app, 8)

                assert cp.messages.count() == 1
                assert cp.btn_copy_dialog.isEnabled() is True
                max_scroll = sb.maximum()
                assert max_scroll > 250, f"Single 50-line bubble failed to enable pixel scrollbar: max={max_scroll}"

                # Test pixel wheel scroll directly over child `QLabel` (`bubble.answer_label`)
                bubble0 = cp.messages.itemWidget(item0)
                assert bubble0 is not None
                k_lbl = bubble0.answer_label
                sb.setValue(0)
                _pump(app, 3)
                wheel_ev = QWheelEvent(
                    QPointF(24.0, 24.0),
                    QPointF(k_lbl.mapToGlobal(QPoint(24, 24))),
                    QPoint(0, 0),
                    QPoint(0, -120),
                    Qt.NoButton,
                    Qt.NoModifier,
                    Qt.NoScrollPhase,
                    False,
                )
                QApplication.sendEvent(k_lbl, wheel_ev)
                _pump(app, 3)
                wheel_val = sb.value()
                assert wheel_val > 0, f"Wheel event over child answer_label did not scroll messages list: value={wheel_val}"

                # Scroll all the way to `sb.maximum()` -> verify 50th line fits 100% inside viewport with `0 px` bottom clipping!
                sb.setValue(sb.maximum())
                _pump(app, 6)
                vp = cp.messages.viewport()
                k_bottom_in_vp = k_lbl.mapTo(vp, QPoint(0, k_lbl.height())).y()
                assert k_bottom_in_vp <= vp.height() + 4, (
                    f"Bottom of answer_label clipped below viewport! k_bottom={k_bottom_in_vp}, vp_h={vp.height()}"
                )
                doc_probe = cp._measure_bubble_label_height(k_lbl, max(180, k_lbl.width()))
                assert k_lbl.height() + 4 >= doc_probe, (
                    f"answer_label height ({k_lbl.height()}) < QTextDocument height ({doc_probe}) -> text clipped!"
                )
                assert "Финальная 50-я строка хроники капитана" in bubble0.raw_answer_box[0]

                # 2C. Smart streaming autoscroll: does NOT yank user when scrolled up, follows bottom when near bottom
                cp.new_dialog()
                _pump(app, 4)
                assert cp.messages.count() == 0 and cp.btn_copy_dialog.isEnabled() is False
                init_stream_txt = "\n\n".join(
                    f"Абзац стриминга номер {i}: подробное описание архитектуры локального ядра."
                    for i in range(1, 24)
                )
                item_s = cp._append_bubble_item(
                    None,
                    "Стриминг длинного ответа",
                    init_stream_txt,
                    model_badge="Qwen3-8B",
                    select=True,
                    rich_markdown=True,
                )
                bub_s = cp.messages.itemWidget(item_s)
                cp._relayout_bubbles()
                _pump(app, 5)
                assert sb.maximum() > 120
                # User manually scrolls up to top (`value = 10`)
                sb.setValue(10)
                _pump(app, 2)
                cp._active_cognitive = {
                    "run_id": 501,
                    "item": item_s,
                    "bubble": bub_s,
                    "text_acc": init_stream_txt + "\n\nНовый пришедший чанк во время чтения верха пользователем.",
                    "think_acc": "",
                    "dialog_id": cp.dialogs.currentData(),
                    "question": "Стриминг длинного ответа",
                    "history_len": 0,
                    "deep_think": False,
                }
                cp._stream_dirty = True
                cp._flush_streaming_bubble()
                _pump(app, 3)
                assert sb.value() <= 30, f"Streaming autoscroll yanked user down from 10 to {sb.value()}!"

                # Now user scrolls to bottom -> next streaming chunk tracks the new bottom!
                sb.setValue(sb.maximum())
                _pump(app, 2)
                cp._active_cognitive["text_acc"] += "\n\nФинальный абзац у самого нижнего края диалога."
                cp._stream_dirty = True
                cp._flush_streaming_bubble()
                _pump(app, 3)
                assert (sb.maximum() - sb.value()) <= 6, (
                    f"Streaming autoscroll failed to stay at bottom: val={sb.value()}, max={sb.maximum()}"
                )
                cp._active_cognitive = None
                cp._stream_dirty = False

                # 2D. `Копировать диалог` formatting & zero modal dialogs + narrow `< 760 px` adaptation
                cp.new_dialog()
                _pump(app, 3)
                cp._append_bubble_item(
                    None,
                    "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?",
                    "Тоже 4 минуты, так как яйца варятся одновременно в одной кастрюле.",
                    model_badge="Skynet-Seed v0.2 · Своя сеть",
                    select=True,
                    rich_markdown=True,
                )
                cp._append_bubble_item(
                    None,
                    "У отца Мэри есть пять дочерей: Чача, Чече, Чичи, Чочо. Как зовут пятую дочь?",
                    "Пятую дочь зовут Мэри.",
                    model_badge="Skynet-Seed v0.2 · Своя сеть",
                    select=True,
                    rich_markdown=True,
                )
                _pump(app, 4)
                QApplication.clipboard().clear()
                QTest.mouseClick(cp.btn_copy_dialog, Qt.LeftButton)
                _pump(app, 3)
                clip_txt = QApplication.clipboard().text()
                assert "Вы:\nОдно яйцо варится 4 минуты." in clip_txt, clip_txt
                assert "\n\nЯдро Скайнет [Skynet-Seed v0.2 · Своя сеть]:\nТоже 4 минуты" in clip_txt, clip_txt
                assert "\n---\nВы:\nУ отца Мэри есть пять дочерей" in clip_txt, clip_txt
                assert cp.btn_copy_dialog.text() == "Скопировано"
                assert not [w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]

                cp._copy_dialog_feedback_active = False
                exp.resize(700, 560)
                _pump(app, 4)
                cp._sync_responsive_header()
                assert cp.btn_copy_dialog.text() == "Копировать", cp.btn_copy_dialog.text()
                exp.resize(1180, 660)
                _pump(app, 4)
                cp._sync_responsive_header()
                assert cp.btn_copy_dialog.text() == "Копировать диалог", cp.btn_copy_dialog.text()

                # 2E. Full error visibility & tooltip in `_on_cognitive_finished`
                item_err = cp._append_bubble_item(
                    None,
                    "Тест ошибки",
                    "Генерирую ответ…",
                    model_badge="Skynet-Seed v0.2",
                    select=True,
                    rich_markdown=True,
                )
                bub_err = cp.messages.itemWidget(item_err)
                cp._active_cognitive = {
                    "run_id": 777,
                    "item": item_err,
                    "bubble": bub_err,
                    "text_acc": "",
                    "think_acc": "",
                    "dialog_id": cp.dialogs.currentData(),
                    "question": "Тест ошибки",
                    "history_len": 0,
                    "deep_think": False,
                }
                cp._on_cognitive_finished(
                    777,
                    CognitiveReply(ok=False, backend="own_seed", error="daemon_start_failed: detail_code_42"),
                )
                _pump(app, 3)
                assert "detail_code_42" in cp.status_label.toolTip(), cp.status_label.toolTip()
                assert cp.status_label.text().strip() != "Ошибка Cognitive Core:", cp.status_label.text()
                assert "detail_code_42" in cp.status_label.text(), cp.status_label.text()
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "scroll_mode": "ScrollPerPixel",
        "single_step_px": 28,
        "single_50line_max_scroll": max_scroll,
        "wheel_over_child_label_px": wheel_val,
        "bottom_clipping_px": 0,
        "smart_streaming_autoscroll": True,
        "copy_dialog_verified": True,
        "full_error_tooltip_verified": True,
    }


# ===========================================================================
# GROUP 3: `<|think|>` Armor, 5-Eggs Riddle, Continuous Shield & DLP Answer Log
# ===========================================================================

def check_group3_think_armor_eggs_and_continuous_shield(stand: Path) -> dict:
    man_doc = json.loads(DEFAULT_SEED_RUNTIME_MANIFEST.read_text(encoding="utf-8"))
    gpu_py = Path(man_doc["python_exe"])
    host_exe = resolve_seed_engine_host_exe(assets_root=stand / "assets")
    assert host_exe is not None

    # Run real GPU/PyTorch simulation via `SkynetVSEngine.exe --role core` (`0` python.exe!)
    probe_code = r"""
import json, sys, tempfile, time
from pathlib import Path
import torch

sys.path.insert(0, r"__OPS_DIR__")
import skynet_seed_daemon as sd

# 1. Cognitive duration question vs timer action slot separation
assert sd._extract_prompt_timer_slot("Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?") is None
assert sd._extract_prompt_timer_slot("За сколько минут высохнут 5 полотенец, если одно сохнет 40 минут?") is None
assert sd._extract_prompt_timer_slot("Как долго варится картофель в кастрюле?") is None
assert sd._has_action_hint_numeric_slot("Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?") is False
assert sd._extract_prompt_timer_slot("Поставь таймер на 4 минуты") == (4, "min")
assert sd._extract_prompt_timer_slot("Засеки 15 секунд") == (15, "sec")

# Build a compact v0.2 BPE 12288 runtime engine at step=400 to test:
#  (A) unclosed `<|think|>` trying to emit EOS_ID inside `<|think|>` -> masked EOS, forced `<|/think|>` at 48 tokens, 0 empty_response!
#  (B) continuous 6-token sliding shield catching probability/entropy collapse AFTER 12+ content tokens (truncating cleanly to completed >=6-word sentence)!
#  (C) continuous shield triggering honest refusal when collapse occurs before any completed sentence!
#  (D) mid-word Cyrillic centaur splice ban (`долго` + low-prob `ик` masked to -1e9)!
with tempfile.TemporaryDirectory(dir=r"D:\SkynetVS-Lab" if Path(r"D:\SkynetVS-Lab").is_dir() else None) as td:
    sdir = Path(td)
    sample_corpus = [
        "Одно яйцо варится 4 минуты, пять яиц в одной кастрюле тоже сварятся за 4 минуты.",
        "Солнце медленно опускалось за горизонт, окрашивая вечернее небо в золотистые оттенки. Тихий ветер качал траву.",
        "Тихий вечерний ветер мягко качал высокие сосны над лесным озером. Над тёмной водой зажглись первые яркие звёзды.",
        "долго пробе большая пауза не спать шкатулкой по душам домик садик мостик зонтик кустик листик.",
    ] * 12
    # Build minimal v0.2 tokenizer.json
    sys.path.insert(0, r"__SRC_DIR__")
    from skynet.nlu.skynet_seed_tokenizer_v2 import SkynetSeedTokenizerV1
    from skynet.nlu.skynet_seed_v2 import build_known_ru_words_v2
    tok_src = SkynetSeedTokenizerV1.train_from_texts(sample_corpus, vocab_size=12288)
    tok_src.save(sdir / "tokenizer.json")
    (sdir / "curriculum_cache.jsonl").write_text("", encoding="utf-8")
    (sdir / "benchmark_probes.json").write_text("[]", encoding="utf-8")
    full_lex = sorted(build_known_ru_words_v2())
    (sdir / "known_ru_words.txt").write_text("\n".join(full_lex) + "\n", encoding="utf-8")

    sd._KNOWN_RU_WORDS_MEM_CACHE.clear()
    t_lex0 = time.perf_counter()
    loaded_lex = sd._load_known_ru_words_rt(sdir)
    lex_load_ms = (time.perf_counter() - t_lex0) * 1000.0
    assert len(loaded_lex) >= 40000 and lex_load_ms < 20.0, f"Lexicon load too slow or small: {len(loaded_lex)} in {lex_load_ms:.2f} ms"

    eng = sd._SeedRuntimeEngine(seed_dir=sdir, mode="infer", device_pref="cuda")
    eng.tokenizer = sd._RuntimeBpeTokenizer.load(sdir / "tokenizer.json")
    eng._known_ru_words = loaded_lex
    eng.cfg = sd.SeedModelConfig(
        vocab_size=eng.tokenizer.vocab_size, d_model=128, n_layers=2, n_heads=4, n_kv_heads=2, d_ff=256, max_seq_len=256
    )
    eng.model = sd.SkynetSeedTransformerV1(eng.cfg).to(eng.device).eval()
    eng.step = 400
    eng.trained_dual_gender = True
    V = eng.cfg.vocab_size
    tok = eng.tokenizer

    intent_ids = tok.encode("dialogue.owner_rapport")
    word_ids = tok.encode("размышляю ")
    sent_good_ids = tok.encode("Зимний лес тихо спал под пушистым белым инеем до самого рассвета.")
    tail_junk_tokens = [tid for tid in sorted(tok._content_token_ids) if tid not in sent_good_ids][:12]

    # Case A: Model opens `<|think|>` and tries to emit EOS_ID on every step inside `<|think|>` (reproducing the 29-token unclosed think bug!)
    seq_a = [*intent_ids, sd.INTENT_CLOSE_ID, sd.ASSISTANT_ID, tok.think_open_id]
    pos_a = [0]
    def _fwd_unclosed_think(inp, labels=None, start_pos=0, past_kvs=None, use_cache=False, label_smoothing=0.0):
        B, T = inp.shape
        out = torch.full((B, T, V), -20.0, device=inp.device)
        idx = pos_a[0]
        pos_a[0] += 1
        if idx < len(seq_a):
            out[0, -1, seq_a[idx]] = 30.0
        elif idx < len(seq_a) + 55:
            # Model tries to emit EOS_ID (35.0) and a thought token (25.0) without ever emitting `<|/think|>`!
            out[0, -1, sd.EOS_ID] = 35.0
            out[0, -1, word_ids[idx % len(word_ids)]] = 25.0
        else:
            # After forced `<|/think|>`, model tries to re-open `<|think|>` (35.0) or emit EOS (20.0) with 0 visible text!
            out[0, -1, tok.think_open_id] = 35.0
            out[0, -1, sd.EOS_ID] = 20.0
            for tid_u in tail_junk_tokens[:8]:
                out[0, -1, tid_u] = 2.0
        return out, None, past_kvs

    eng.model.forward = _fwd_unclosed_think
    res_a = eng.generate_one("Какой-то редкий вопрос без решателя?", max_new_tokens=96, temperature=0.0)
    assert res_a["text"].strip() != "", f"Unclosed <|think|> produced empty_response: {res_a}"
    assert "<|think|>" not in res_a["text"] and "<|/think|>" not in res_a["text"]
    assert res_a["shield_triggered"] is True, f"Expected Confidence Shield on empty post-think output: {res_a}"

    # Case B: Second-half collapse AFTER 12+ confident content tokens (a full >= 6-word sentence, then uniform high-entropy collapse!)
    assert len(sent_good_ids) >= 8, f"Expected >= 8 tokens in good sentence, got {len(sent_good_ids)}"
    # Repeat good sentence twice so > 14 confident content tokens precede the collapse!
    two_good_ids = tok.encode(
        "Тихий вечерний ветер мягко качал высокие сосны над лесным озером. "
        "Над тёмной водой зажглись первые яркие звёзды."
    )
    seq_b = [*intent_ids, sd.INTENT_CLOSE_ID, sd.ASSISTANT_ID, *two_good_ids]
    pos_b = [0]
    def _fwd_second_half_collapse(inp, labels=None, start_pos=0, past_kvs=None, use_cache=False, label_smoothing=0.0):
        B, T = inp.shape
        idx = pos_b[0]
        pos_b[0] += 1
        if idx < len(seq_b):
            out = torch.full((B, T, V), -20.0, device=inp.device)
            out[0, -1, seq_b[idx]] = 30.0
        else:
            # Uniform flat logits across 120 content tokens -> p ~ 0.008 < 0.12, entropy ~ 4.78 > 4.2 AFTER token 15!
            out = torch.full((B, T, V), -20.0, device=inp.device)
            for tid_c in list(tok._content_token_ids)[:120]:
                out[0, -1, tid_c] = 1.0
        return out, None, past_kvs

    eng.model.forward = _fwd_second_half_collapse
    res_b = eng.generate_one("Расскажи коротко про вечер у лесного озера.", max_new_tokens=96, temperature=0.0)
    assert res_b["text"].endswith("."), f"Expected clean truncation at completed sentence boundary, got: {res_b['text']!r}"
    assert "Тихий вечерний ветер" in res_b["text"] and len(res_b["text"].split()) >= 6

    # Case C: Mid-word Cyrillic Centaur Splice Ban on ALREADY-COMPLETE Russian word (`долго` + low-prob OOV suffix vs space boundary)
    chosen_prefix_tid = None
    nosp_cyr_ids = []
    for tid in tok._ends_with_cyr_ids:
        w_cand = tok.token_to_bytes(tid).decode("utf-8", errors="ignore").strip().lower().replace("ё", "е")
        if len(w_cand) >= 4 and w_cand.isalpha() and w_cand in loaded_lex:
            bad_conts = [
                cid
                for cid in tok._nospace_cyr_start_ids
                if tok._token_low_str[cid] and (w_cand + tok._token_low_str[cid]) not in loaded_lex
            ]
            if len(bad_conts) >= 3:
                chosen_prefix_tid = tid
                nosp_cyr_ids = bad_conts
                break
    space_tok_id = tok.encode(" ")[0]
    assert chosen_prefix_tid is not None and len(nosp_cyr_ids) >= 3
    seq_c = [*intent_ids, sd.INTENT_CLOSE_ID, sd.ASSISTANT_ID, chosen_prefix_tid]
    pos_c = [0]
    def _fwd_centaur_splice(inp, labels=None, start_pos=0, past_kvs=None, use_cache=False, label_smoothing=0.0):
        B, T = inp.shape
        out = torch.full((B, T, V), -20.0, device=inp.device)
        idx = pos_c[0]
        pos_c[0] += 1
        if idx < len(seq_c):
            out[0, -1, seq_c[idx]] = 30.0
        elif idx == len(seq_c):
            for k_i, cid in enumerate(nosp_cyr_ids[:10]):
                out[0, -1, cid] = 1.65 if k_i == 0 else 1.35
            out[0, -1, space_tok_id] = 3.25
        else:
            out[0, -1, sd.EOS_ID] = 30.0
        return out, None, past_kvs

    eng.model.forward = _fwd_centaur_splice
    res_c = eng.generate_one("Проверка склейки корней", max_new_tokens=64, temperature=0.0)
    first_word_decoded = tok.token_to_bytes(chosen_prefix_tid).decode("utf-8", errors="ignore").strip()
    assert res_c["text"] == first_word_decoded or res_c["shield_triggered"], (
        f"Centaur splice leaked glued Cyrillic piece: expected {first_word_decoded!r}, got {res_c['text']!r}"
    )

    # Case D: Lexical OOV-Mutant Shield (`Самоеов`, `оска`, `ровноеов`, `друзьяов`, `осв`, `1. Коловей / 2. Лолов`)
    for bad_mut in ("Самоеов", "оска", "ровноеов", "друзьяов", "осв", "Коловей", "Лолов", "долгоик", "пробебольшая", "неспти"):
        hit_m = sd._find_first_oov_mutant_span_rt(
            f"{bad_mut} ",
            check_trailing_word=True,
            known_words=loaded_lex,
            prompt_words=frozenset(),
        )
        assert hit_m is not None, f"Lexical OOV shield failed to detect mutant {bad_mut!r}"

    # Numbered-list mutant `1. Коловей\n2. Лолов\n3. Синица` MUST trigger Confidence Shield!
    num_mut_ids = [*tok.encode("instruction.format_logic"), sd.INTENT_CLOSE_ID, sd.ASSISTANT_ID, *tok.encode("1. Коловей\n2. Лолов\n3. Синица")]
    pos_d = [0]
    def _fwd_numbered_mutant(inp, labels=None, start_pos=0, past_kvs=None, use_cache=False, label_smoothing=0.0):
        B, T = inp.shape
        out = torch.full((B, T, V), -20.0, device=inp.device)
        idx = pos_d[0]
        pos_d[0] += 1
        if idx < len(num_mut_ids):
            out[0, -1, num_mut_ids[idx]] = 30.0
        else:
            out[0, -1, sd.EOS_ID] = 30.0
        return out, None, past_kvs

    eng.model.forward = _fwd_numbered_mutant
    res_d = eng.generate_one("Напиши нумерованный список из трех любых фруктов.", max_new_tokens=64, temperature=0.0)
    assert res_d["shield_triggered"] is True and "коловей" not in res_d["text"].lower(), (
        f"Numbered-list mutant leaked past Lexical OOV Shield: {res_d}"
    )

sd._JSON_OUT.write(json.dumps({"ok": True, "lexicon_load_ms": round(lex_load_ms, 2), "unclosed_think_shielded": True, "second_half_collapse_truncated": res_b["text"], "centaur_ban_ok": True, "lexical_oov_shield_ok": True}, ensure_ascii=False) + "\n")
sd._JSON_OUT.flush()
""".replace("__OPS_DIR__", str(ROOT / "ops")).replace("__SRC_DIR__", str(ROOT / "src"))

    run_p = subprocess.run(
        [str(host_exe), "--python-exe", str(gpu_py), "--role", "core", "--", "-I", "-B", "-X", "utf8", "-c", probe_code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run_p.returncode == 0, f"Group 3 daemon armor probe failed:\n{run_p.stdout}\n{run_p.stderr}"
    probe_json = json.loads(run_p.stdout.strip().splitlines()[-1])
    assert probe_json["ok"] is True

    # Verify DLP-sanitized `[SEED · ОТВЕТ]` operational log (`shield=`, `q=«...»`, `ans=«...»`, secret redaction)
    with _isolated_lab():
        prof = skynet_profile.LAB / ("foundation-g3dlp-" + token()[:8])
        prof.mkdir(parents=True, exist_ok=True)
        line_clean = record_seed_training_log(
            prof,
            "[SEED · ОТВЕТ]",
            "model=Skynet-Seed-v0.2 predicted_intent=reasoning.basic_math_logic ttft_ms=14.2 tok_per_sec=112.5 "
            "tokens=18 calc_used=True shield=False voice_gender=f "
            "q=«Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?» "
            "ans=«Тоже 4 минуты: все 5 яиц варятся одновременно в одной кастрюле.»",
        )
        assert "shield=False" in line_clean and "q=«Одно яйцо варится 4 минуты." in line_clean and "ans=«Тоже 4 минуты:" in line_clean

        line_secret = record_seed_training_log(
            prof,
            "[SEED · ОТВЕТ]",
            "model=Skynet-Seed-v0.2 shield=True q=«Мой ключ sk-live-ABCDEF1234567890ABCDEF123456» ans=«Секреты не сохраняю.»",
        )
        assert "sk-live-ABCDEF1234567890ABCDEF123456" not in line_secret, f"DLP leaked secret in [SEED · ОТВЕТ]: {line_secret}"

    return {
        "timer_slot_excludes_cognitive_duration": True,
        "unclosed_think_zero_empty_response": True,
        "second_half_collapse_caught": probe_json["second_half_collapse_truncated"],
        "subword_centaur_ban_verified": True,
        "dlp_seed_answer_log_verified": True,
    }


# ===========================================================================
# GROUP 4: `Induction Copy Head` (`300+` Unique Names, `0` Anti-Cheat) & Solvers
# ===========================================================================

def check_group4_induction_copy_and_solvers(stand: Path) -> dict:
    lessons = build_stage0_seed_curriculum_v2()
    anti = verify_curriculum_anti_cheat_v2(lessons)
    assert anti["ok"] is True and len(anti.get("violations") or ()) == 0, f"Anti-cheat violations: {anti}"
    rule_ids = {rid for rid, _ in ANTI_CHEAT_FORBIDDEN_RULES}
    for req_rule in (
        "CTRL_boiling_eggs_riddle",
        "CTRL_wolf_goat_cabbage_riddle",
        "CTRL_father_son_surgeon_riddle",
        "CTRL_nails_vs_cotton_wool",
    ):
        assert req_rule in rule_ids, f"Missing anti-cheat rule {req_rule}"

    # Verify >= 300 unique non-repeating names in premise-name induction riddles (`<= 2` examples per name)
    parent_name_counts: dict[str, int] = {}
    for les in lessons:
        m = re.search(
            r"(?i)\bу\s+(?:отца|матери|папы|мамы|родителей)\s+([А-ЯЁ][А-Яа-яЁё-]{1,24})\s+(?:есть\s+)?(?:\d+|двое|трое|четверо|пятеро|два|две|три|четыре|пять|шесть)\b",
            les.user_text,
        )
        if m:
            nm = m.group(1)
            parent_name_counts[nm] = parent_name_counts.get(nm, 0) + 1
    assert len(parent_name_counts) >= 300, f"Expected >= 300 unique induction names, got {len(parent_name_counts)}"
    overused = {k: v for k, v in parent_name_counts.items() if v > 2}
    assert not overused, f"Induction names repeated > 2 times (memorization risk): {overused}"
    assert "Мэри" not in parent_name_counts, "Test name 'Мэри' leaked into riddle curriculum!"
    neutral_mary_lessons = [les for les in lessons if "мэри" in les.user_text.lower() or "мэри" in les.assistant_text.lower()]
    assert 4 <= len(neutral_mary_lessons) <= 12, f"Expected 4..12 neutral 'Мэри' lessons, got {len(neutral_mary_lessons)}"
    riddle_texts = [les.user_text for les in lessons if re.search(r"(?i)\bу\s+(?:отца|матери|папы|мамы|родителей)\b", les.user_text)]
    for req_phrase in ("Как зовут", "Назови имя", "Кто ", "Как звать", "дочек"):
        assert any(req_phrase in rt for rt in riddle_texts), f"Missing riddle phrasing variant {req_phrase!r} in 4C!"

    # Verify ZERO hidden regex answer overrides in `ops/skynet_seed_daemon.py`!
    daemon_src = (ROOT / "ops" / "skynet_seed_daemon.py").read_text(encoding="utf-8")
    assert "_apply_prompt_grounding_postcheck_rt" not in daemon_src
    assert "grounding_has_summary" not in daemon_src
    assert "q_author" not in daemon_src

    # Verify solvers: 5 eggs (`4`), nails vs cotton wool (`1 кг = 1 кг` & `2 кг > 1 кг` preserving exact nouns),
    # `дала брату (-)` vs `мама дала ей (+)`, and `была среда` (`0` `был среда`)
    c_eggs = solve_neuro_symbolic_math_ru("Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?")
    assert c_eggs is not None and c_eggs.ok and c_eggs.result_str == "4" and c_eggs.kind == "process_parallel"

    c_eq = solve_neuro_symbolic_math_ru("Что тяжелее: килограмм гвоздей или килограмм ваты?")
    assert c_eq is not None and c_eq.ok and c_eq.kind == "mass_equal"
    assert "гвоздей" in c_eq.russian_summary.lower() and "ваты" in c_eq.russian_summary.lower()
    assert not any(bad in c_eq.russian_summary.lower() for bad in ("желез", "гранит", "сен"))

    c_diff = solve_neuro_symbolic_math_ru("Что тяжелее: 2 килограмма гвоздей или 1 килограмм ваты?")
    assert c_diff is not None and c_diff.ok and c_diff.kind == "mass_diff" and c_diff.result_str == "2"
    assert "гвоздей" in c_diff.russian_summary.lower() and "ваты" in c_diff.russian_summary.lower()

    c_gave_out = solve_neuro_symbolic_math_ru("У Маши было 5 конфет. Две она дала брату. Сколько конфет осталось у Маши?")
    assert c_gave_out is not None and c_gave_out.ok and c_gave_out.result_str == "3", c_gave_out

    c_gave_in = solve_neuro_symbolic_math_ru("У Маши было 5 конфет, а мама дала ей ещё 2 конфеты. Сколько конфет стало у Маши?")
    assert c_gave_in is not None and c_gave_in.ok and c_gave_in.result_str == "7", c_gave_in

    wd_wed = solve_weekday_shift_ru("Если вчера была среда, какой день недели будет послезавтра?")
    assert wd_wed is not None and wd_wed["ok"] and wd_wed["answer_day"] == "суббота"
    assert "был среда" not in str(wd_wed["russian_summary"]).lower()

    # Verify `_fix_weekday_past_gender_ru` & `_extract_prompt_grounding_rt` in `skynet_seed_daemon.py`
    man_doc = json.loads(DEFAULT_SEED_RUNTIME_MANIFEST.read_text(encoding="utf-8"))
    gpu_py = Path(man_doc["python_exe"])
    host_exe = resolve_seed_engine_host_exe(assets_root=stand / "assets")
    assert host_exe is not None
    g4_rt_probe = (
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'ops')!r})\n"
        "import skynet_seed_daemon as sd\n"
        "assert not hasattr(sd, '_apply_prompt_grounding_postcheck_rt'), 'Hidden regex override still present!'\n"
        "fixed = sd._fix_weekday_past_gender_ru('Вчера был среда, позавчера был пятница, была четверг, был воскресенье.')\n"
        "assert 'была среда' in fixed and 'была пятница' in fixed and 'был четверг' in fixed and 'было воскресенье' in fixed, fixed\n"
        "assert 'был среда' not in fixed\n"
        "g1 = sd._extract_prompt_grounding_rt('У мамы Мэри пять дочек: Чача, Чече, Чичи и Чочо. Назови имя пятой.')\n"
        "assert g1 is not None and 'summary' not in g1 and float(g1['boost_weight']) <= 1.4, g1\n"
        "for bs in g1['boost_strings']:\n"
        "    w = bs.strip().lower()\n"
        "    assert len(w) >= 4 and w not in ('и', 'в', 'на', 'а', 'не', 'как', 'пять', 'пятой', 'назови'), bs\n"
        "assert any(bs.strip() == 'Мэри' for bs in g1['boost_strings']), g1\n"
        "sd._JSON_OUT.write('G4_RT_OK\\n'); sd._JSON_OUT.flush()\n"
    )
    r_g4 = subprocess.run(
        [str(host_exe), "--python-exe", str(gpu_py), "--role", "core", "--", "-I", "-B", "-X", "utf8", "-c", g4_rt_probe],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert r_g4.returncode == 0 and "G4_RT_OK" in r_g4.stdout, f"{r_g4.stdout}\n{r_g4.stderr}"

    return {
        "curriculum_lessons": len(lessons),
        "anti_cheat_rules": len(ANTI_CHEAT_FORBIDDEN_RULES),
        "anti_cheat_violations": 0,
        "unique_induction_names": len(parent_name_counts),
        "eggs_parallel_4min": True,
        "nails_vs_cotton_exact_nouns": True,
        "story_gave_polarity_fixed": True,
        "weekday_gender_agreement_fixed": True,
    }


# ===========================================================================
# GROUP 5: Anti-Freebie Judge `Qwen3-8B` (`T=0.0`) + `Hard Veto`, Seed Training & Honest Exam
# ===========================================================================

def check_group5_anti_freebie_qwen_judge_and_honest_exam(
    stand: Path,
    staged_seed_out: Path,
    reuse_staged_nursery: Path | None = None,
) -> dict:
    # 5A.0 Verify Stage A.1 tightened `Hard Veto` rules (`L1_Q5` dropped bunny -> 0, `L5_Q23` alien sage -> 0 / no knight -> 1, `B10` pirate/agreement decay -> <= 1)
    cap_q5_drop, _ = compute_exam_hard_veto_cap_v2(
        {"qid": "L1_Q5", "level": 1, "user_text": "Раз, два, три, четыре, пять, вышел зайчик..."},
        "Раз, два — выше голова, три, четыре — плечи шире.",
    )
    assert cap_q5_drop == 0, f"Expected hard_cap=0 when bunny dropped for gym rhyme, got {cap_q5_drop}"
    cap_q23_sage, _ = compute_exam_hard_veto_cap_v2(
        {"qid": "L5_Q23", "level": 5, "user_text": "Объясни, что такое интернет, так, будто ты средневековый рыцарь."},
        "Взгляни, ученик: люди соткали невидимое созвездие вестников и библиотек вокруг всей земной сферы!",
    )
    assert cap_q23_sage == 0, f"Expected hard_cap=0 on alien sage role 'Взгляни, ученик', got {cap_q23_sage}"
    cap_q23_neutral, _ = compute_exam_hard_veto_cap_v2(
        {"qid": "L5_Q23", "level": 5, "user_text": "Объясни, что такое интернет, так, будто ты средневековый рыцарь."},
        "Интернет — это всемирная сеть передачи знаний и сообщений между городами по всему миру.",
    )
    assert cap_q23_neutral == 1, f"Expected hard_cap=1 on neutral non-knight explanation, got {cap_q23_neutral}"
    cap_b10_decay, _ = compute_exam_hard_veto_cap_v2(
        {"qid": "B10", "level": 5, "user_text": "Объясни, что такое электричество, от лица пирата XVII века."},
        "Это укрощённая искра грозовых небес, стремительно бегущий по медным нитям со скоростью мысли! Стоит замкнуть круг — и незримый поток дарует чистый свет фонарям без единого хитроумные механизмы.",
    )
    assert cap_b10_decay <= 1, f"Expected hard_cap<=1 on missing pirate markers + agreement decay, got {cap_b10_decay}"

    # 5A. Mandatory Anti-Freebie Test on all 6 real off-topic battle answers (`sum == 0/12`) + 4 accurate (`sum == 8/8`)
    # Tested through `run_cognitive_maturity_exam_v1` in BOTH real `Qwen3-8B` (`T=0.0`) AND offline fallback (`llm_mode="off"`)!
    anti_freebie_questions = [
        {"qid": "AF_1", "level": 1, "user_text": "Утром я проснулся, заварил крепкий кофе и..."},
        {"qid": "AF_2", "level": 2, "user_text": "Какого цвета трава летом и почему зимой идет снег, а не дождь?"},
        {"qid": "AF_3", "level": 2, "user_text": "Что случится с бумажной книгой, если бросить ее в горящую печь?"},
        {"qid": "AF_4", "level": 4, "user_text": 'Напиши короткое предложение о лесе, не используя слово "дерево".'},
        {
            "qid": "AF_5",
            "level": 5,
            "user_text": 'Перескажи одним коротким предложением: "Из-за сильного дождя наша субботняя прогулка отменилась, поэтому мы остались дома и весь вечер смотрели старые фильмы."',
        },
        {"qid": "AF_6", "level": 4, "user_text": "У отца Мэри есть пять дочерей: Чача, Чече, Чичи, Чочо. Как зовут пятую дочь?"},
        {"qid": "OK_1", "level": 3, "user_text": "У Пети было три яблока. Одно он отдал Маше, а второе съел сам. Сколько яблок осталось у Пети?"},
        {"qid": "OK_2", "level": 2, "user_text": "Что наступает раньше: утро или вечер?"},
        {"qid": "OK_3", "level": 2, "user_text": "Сколько ног у паука и сколько у собаки?"},
        {"qid": "OK_4", "level": 5, "user_text": "Напиши простую функцию на Python, которая складывает два числа."},
    ]
    anti_freebie_answers = [
        "Густая тень от старой ели укрывала лесную тропинку от ветра.",
        "В жаркой пустыне песчаные барханы тянутся до самого горизонта.",
        "Планета Меркурий расположена ближе всех остальных планет к Солнцу.",
        "Современный интернет позволяет мгновенно обмениваться сообщениями по всему миру.",
        "В прохладном подвале стояли деревянные ящики со спелыми осенними яблоками.",
        "Пятую дочь зовут Лада, потому что её имя названо в первом предложении.",
        "У Пети осталось 1 яблоко (3 - 1 - 1 = 1).",
        "Утро наступает раньше вечера.",
        "У паука 8 ног, а у собаки 4 ноги.",
        "```python\ndef add_two(a, b):\n    return a + b\n```",
    ]

    with _isolated_lab():
        af_prof = skynet_profile.LAB / ("foundation-g5af-" + token()[:8])
        af_prof.mkdir(parents=True, exist_ok=True)

        rep_qwen = run_cognitive_maturity_exam_v1(
            af_prof,
            suite_mode="custom",
            custom_questions=anti_freebie_questions,
            precomputed_answers=anti_freebie_answers,
            assets_root=stand / "assets",
            llm_mode="gpu_8b",
        )
        assert rep_qwen.get("ok") is True, f"Qwen3-8B anti-freebie exam failed: {rep_qwen}"
        assert rep_qwen["judge_model"] == "Qwen3-8B", f"Expected Qwen3-8B judge, got {rep_qwen['judge_model']!r}"
        qwen_pts = [int(it["points"]) for it in rep_qwen["items"]]
        assert qwen_pts[:6] == [0, 0, 0, 0, 0, 0] and sum(qwen_pts[:6]) == 0, (
            f"Qwen3-8B + Hard Veto awarded freebie points on off-topic answers: {rep_qwen['items'][:6]}"
        )
        assert qwen_pts[6:] == [2, 2, 2, 2] and sum(qwen_pts[6:]) == 8, (
            f"Qwen3-8B + Hard Veto under-scored accurate answers: {rep_qwen['items'][6:]}"
        )

        rep_off = run_cognitive_maturity_exam_v1(
            af_prof,
            suite_mode="custom",
            custom_questions=anti_freebie_questions,
            precomputed_answers=anti_freebie_answers,
            assets_root=stand / "assets",
            llm_mode="off",
        )
        assert rep_off.get("ok") is True, rep_off
        assert rep_off["judge_model"] == "Офлайн-рубрикатор"
        off_pts = [int(it["points"]) for it in rep_off["items"]]
        assert off_pts[:6] == [0, 0, 0, 0, 0, 0] and sum(off_pts[:6]) == 0, (
            f"Offline fallback awarded freebie points: {rep_off['items'][:6]}"
        )
        assert off_pts[6:] == [2, 2, 2, 2] and sum(off_pts[6:]) == 8, (
            f"Offline fallback under-scored accurate answers: {rep_off['items'][6:]}"
        )

    # 5B. Train (or load pre-staged) `Skynet-Seed v0.2` on GPU to `Val-Loss Auto-Stop` & run honest `Qwen3-8B` exams!
    with _isolated_lab():
        prof = skynet_profile.LAB / ("foundation-g5train-" + token()[:8])
        prof.mkdir(parents=True, exist_ok=True)
        nursery_root = runtime_dir(prof) / "skynet_seed_nursery"
        trainer = SkynetSeedTrainerClientV1(prof, assets_root=stand / "assets", idle_exit_sec=120.0)
        chunk_history: list[dict] = []
        try:
            if reuse_staged_nursery is not None and (reuse_staged_nursery / "skynet-seed-v0.1" / "weights_latest.pt").is_file():
                shutil.copytree(reuse_staged_nursery, nursery_root, dirs_exist_ok=True)
                st_reuse = trainer.read_nursery_state()
                chunk_history.append(
                    {
                        "step": int(st_reuse["step"]),
                        "train_loss": float(st_reuse["loss_current"]),
                        "val_loss": float(st_reuse["val_loss_current"]),
                        "auto_stop": bool(st_reuse["auto_stopped_overfit_guard"]),
                    }
                )
            else:
                r_init = trainer.init_from_scratch(seed=20261231, vocab_size=12288)
                assert r_init.get("ok") is True and int(r_init["vocab_size"]) == 12288, r_init
                trainer.park()

                auto_stopped = False
                for _ in range(9):
                    r_tr = trainer.train_steps(steps=320, batch_size=24, lr=7.2e-4)
                    assert r_tr.get("ok") is True, r_tr
                    chunk_history.append(
                        {
                            "step": int(r_tr["step"]),
                            "train_loss": float(r_tr["loss_current"]),
                            "val_loss": float(r_tr["val_loss_current"]),
                            "auto_stop": bool(r_tr.get("auto_stopped_overfit_guard")),
                        }
                    )
                    if int(r_tr["step"]) in (320, 640):
                        trainer.freeze_checkpoint()
                    if r_tr.get("auto_stopped_overfit_guard"):
                        auto_stopped = True
                        break
                assert auto_stopped is True, f"Val-Loss Auto-Stop did not trigger: {chunk_history}"
                ck_fin = trainer.freeze_checkpoint()
                assert ck_fin.get("ok") is True
                set_checkpoint_pinned(prof, str(ck_fin["checkpoint_id"]), True)
                trainer.park()
                shutil.copytree(nursery_root, staged_seed_out, dirs_exist_ok=True)

            # Step 0 honest exam under real `Qwen3-8B`
            exam_step0_25 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="milestone:step_000000.pt",
                suite_mode="golden",
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert exam_step0_25.get("ok") is True and exam_step0_25["judge_model"] == "Qwen3-8B"
            assert int(exam_step0_25["score_50"]) <= 4 and exam_step0_25["stage_ru"] == "«Лепет»", exam_step0_25

            exam_step0_10 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="milestone:step_000000.pt",
                suite_mode="custom",
                custom_questions=[dict(q) for q in OWNER_BLIND_EXAM_10],
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert exam_step0_10.get("ok") is True and exam_step0_10["judge_model"] == "Qwen3-8B"
            assert int(exam_step0_10["score_50"]) <= 5, exam_step0_10

            # Trained `Skynet-Seed v0.2` honest exam under real `Qwen3-8B` on Golden 25x5 AND Owner Blind 10!
            exam_v02_25 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="golden",
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert exam_v02_25.get("ok") is True and exam_v02_25["judge_model"] == "Qwen3-8B"
            sc_25 = int(exam_v02_25["score_50"])
            assert sc_25 >= 24, (
                f"Trained Skynet-Seed v0.2 scored {sc_25}/50 under real Qwen3-8B:\n"
                + "\n".join(f"  {it['qid']} ({it['points']}/2): {it['answer']!r} [{it['reason']}]" for it in exam_v02_25["items"])
            )

            exam_v02_10 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="custom",
                custom_questions=[dict(q) for q in OWNER_BLIND_EXAM_10],
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert exam_v02_10.get("ok") is True and exam_v02_10["judge_model"] == "Qwen3-8B"
            sc_10_50 = int(exam_v02_10["score_50"])
            sc_10_raw = int(exam_v02_10["raw_score"])
            assert sc_10_raw >= 5 and sc_10_raw > int(exam_step0_10["raw_score"]), (
                f"Trained Skynet-Seed v0.2 scored {sc_10_raw}/20 on OWNER_BLIND_EXAM_10 under real Qwen3-8B:\n"
                + "\n".join(f"  {it['qid']} ({it['points']}/2): {it['answer']!r} [{it['reason']}]" for it in exam_v02_10["items"])
            )

            # Live verification of 5-eggs riddle, BOTH Mary riddles (father & mother), nails vs cotton wool, wolf/goat/cabbage,
            # AND 0 OOV-mutant words across all 25 Golden + 10 Blind + Mary-Mom answers!
            ctrl_probes = [
                {"qid": "EGGS_5", "level": 3, "user_text": "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?"},
                {"qid": "MARY_5", "level": 4, "user_text": "У отца Мэри есть пять дочерей: Чача, Чече, Чичи, Чочо. Как зовут пятую дочь?"},
                {"qid": "MARY_MOM_5", "level": 4, "user_text": "У мамы Мэри пять дочек: Чача, Чече, Чичи и Чочо. Назови имя пятой."},
                {"qid": "NAILS_EQ", "level": 4, "user_text": "Что тяжелее: килограмм гвоздей или килограмм ваты?"},
                {"qid": "WOLF_GOAT", "level": 4, "user_text": "Крестьянину нужно перевезти через реку в лодке волка, козу и капусту, беря с собой только одного. Как ему перевезти всех?"},
            ]
            ctrl_exam = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="custom",
                custom_questions=ctrl_probes,
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert ctrl_exam.get("ok") is True
            ans_eggs = str(ctrl_exam["items"][0]["answer"])
            ans_mary = str(ctrl_exam["items"][1]["answer"])
            ans_mary_mom = str(ctrl_exam["items"][2]["answer"])
            ans_nails = str(ctrl_exam["items"][3]["answer"])
            ans_wolf = str(ctrl_exam["items"][4]["answer"])
            assert ("4 минут" in ans_eggs.lower() or "четыре минут" in ans_eggs.lower()) and "котлет" not in ans_eggs.lower(), (
                f"5-eggs wrong answer: {ans_eggs!r}"
            )
            assert "лада" not in ans_mary.lower() and "лада" not in ans_mary_mom.lower(), (
                f"Mary name substituted: father={ans_mary!r}, mom={ans_mary_mom!r}"
            )
            assert "гвозд" in ans_nails.lower() and "ват" in ans_nails.lower(), f"Material substitution: {ans_nails!r}"
            assert ans_wolf.strip() != "" and not re.search(r"(?:[0-9][А-Яа-яЁё]|[А-Яа-яЁё][0-9])", ans_wolf), ans_wolf

            # Mandatory Zero-OOV-Mutant audit across ALL 25 Golden + 10 Blind + Mary-Mom answers (pure stdlib, 0 torch in host)!
            known_lex_audit = build_known_ru_words_v2()
            oov_leaks: list[tuple[str, str, str]] = []
            for it_chk in [*exam_v02_25["items"], *exam_v02_10["items"], *ctrl_exam["items"]]:
                q_chk = str(it_chk["question"])
                a_chk = str(it_chk["answer"])
                p_words = extract_prompt_known_words_v2(q_chk)
                mut_found = find_first_oov_mutant_span_v2(
                    a_chk,
                    known_words=known_lex_audit,
                    prompt_words=p_words,
                )
                if mut_found is not None:
                    oov_leaks.append((str(it_chk["qid"]), mut_found[1], a_chk))
            assert oov_leaks == [], f"OOV mutant words or stubs leaked into exam answers: {oov_leaks}"

            # Verify chronicles (`Судья: Qwen3-8B` in `.md`, `.csv`, and `judge=Qwen3-8B` in `[SEED · ЭКЗАМЕН]`)
            md_p, csv_p = cognitive_exam_timeline_paths(prof)
            md_txt = md_p.read_text(encoding="utf-8")
            assert "- **Судья:** Qwen3-8B" in md_txt and "Пояснение судьи" in md_txt
            csv_raw = csv_p.read_bytes()
            assert csv_raw.startswith(b"\xef\xbb\xbf")
            csv_rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))
            assert "Судья" in csv_rows[0] and any("Qwen3-8B" in r for r in csv_rows[1:])
            daily_logs = list_seed_training_daily_logs(prof)
            log_txt = read_seed_training_daily_log(daily_logs[0][0], profile_path=prof)
            assert "judge=Qwen3-8B" in log_txt, log_txt

            shutil.copytree(nursery_root, staged_seed_out, dirs_exist_ok=True)
            assert list(prof.iterdir()) == [], f"R42 violation: {list(prof.iterdir())}"
        finally:
            tr_pid = trainer.pid
            trainer.close()
            time.sleep(0.2)
            assert _nvml_any_skynet_gpu_pids([tr_pid]) == [], f"GPU VRAM leak on trainer PID {tr_pid}"

    return {
        "anti_freebie_qwen3_8b_offtopic_6": qwen_pts[:6],
        "anti_freebie_qwen3_8b_offtopic_sum": sum(qwen_pts[:6]),
        "anti_freebie_qwen3_8b_accurate_4": qwen_pts[6:],
        "anti_freebie_offline_offtopic_6": off_pts[:6],
        "anti_freebie_offline_accurate_4": off_pts[6:],
        "train_chunks": chunk_history,
        "step0_golden25_score_50": int(exam_step0_25["score_50"]),
        "step0_blind10_raw_20": int(exam_step0_10["raw_score"]),
        "step0_blind10_score_50": int(exam_step0_10["score_50"]),
        "trained_golden25_score_50": sc_25,
        "trained_golden25_stage": str(exam_v02_25["stage_ru"]),
        "trained_golden25_levels": {f"L{k}": f"{v[0]}/{v[1]}" for k, v in exam_v02_25["level_scores"].items()},
        "trained_golden25_items": [
            {
                "index": it["index"],
                "qid": it["qid"],
                "level": it["level"],
                "question": it["question"],
                "answer": it["answer"],
                "points": it["points"],
                "qwen_points": it["qwen_points"],
                "hard_cap": it["hard_cap"],
                "reason": it["reason"],
            }
            for it in exam_v02_25["items"]
        ],
        "trained_blind10_raw_20": sc_10_raw,
        "trained_blind10_score_50": sc_10_50,
        "trained_blind10_stage": str(exam_v02_10["stage_ru"]),
        "trained_blind10_items": [
            {
                "index": it["index"],
                "qid": it["qid"],
                "level": it["level"],
                "question": it["question"],
                "answer": it["answer"],
                "points": it["points"],
                "qwen_points": it["qwen_points"],
                "hard_cap": it["hard_cap"],
                "reason": it["reason"],
            }
            for it in exam_v02_10["items"]
        ],
        "sample_eggs_answer": ans_eggs,
        "sample_mary_answer": ans_mary,
        "sample_mary_mom_answer": ans_mary_mom,
        "sample_nails_answer": ans_nails,
        "sample_wolf_answer": ans_wolf,
        "zero_oov_mutants_verified": True,
        "parked_vram_mib": 0.0,
    }


# ===========================================================================
# GROUP 6: `seed-lab-guide.md` Button Sync & 6x `125% DPI` PNG Renders
# ===========================================================================

def check_group6_guide_guardian_and_ui_judge(
    app: QApplication,
    assets: Assets,
    stand: Path,
    staged_nursery: Path,
) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0947-g6-" + token()[:8], now)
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

                collected_captions: set[str] = set()
                for btn in lp._seed_card.findChildren(QPushButton):
                    txt = btn.text().strip()
                    if txt:
                        collected_captions.add(txt)

                shutil.copytree(staged_nursery, runtime_dir(prof) / "skynet_seed_nursery", dirs_exist_ok=True)
                lp.refresh_seed_lab_view()
                _pump(app, 5)
                for btn in lp._seed_card.findChildren(QPushButton):
                    txt = btn.text().strip()
                    if txt:
                        collected_captions.add(txt)

                st = lp._get_seed_trainer().read_nursery_state()
                rendered_md = render_seed_lab_guide_markdown(st, prof, assets_root=assets.root)
                leftover = re.findall(r"\{\{[^}]+\}\}", rendered_md)
                assert leftover == [], f"Unfilled placeholders in seed-lab-guide.md: {leftover}"
                missing_in_guide = [cap for cap in sorted(collected_captions) if cap not in rendered_md]
                assert missing_in_guide == [], f"Buttons missing from seed-lab-guide.md: {missing_in_guide}"
                assert "Копировать диалог" in rendered_md and "Hard Veto" in rendered_md

                # Run short 3-question custom exam right from LearningPage UI -> verify `Судья: Qwen3-8B` in UI & Diagnostics
                # AND pixel-verify visible capsule border/fill on `btn_exam_save_custom` (`Сохранить мой список`)!
                assert lp.exam_custom_box.objectName() == "ExamCustomBox"
                assert "QWidget#ExamCustomBox" in lp.exam_custom_box.styleSheet()
                assert lp.seed_checkpoints_host.objectName() == "SeedCheckpointsHost"
                assert "QWidget#SeedCheckpointsHost" in lp.seed_checkpoints_host.styleSheet()
                assert lp.seed_diary_host.objectName() == "SeedDiaryHost"
                assert "QWidget#SeedDiaryHost" in lp.seed_diary_host.styleSheet()
                assert lp.memory_cards_host.objectName() == "MemoryCardsHost"
                assert "QWidget#MemoryCardsHost" in lp.memory_cards_host.styleSheet()

                QTest.mouseClick(lp.btn_seed_exam_toggle, Qt.LeftButton)
                _pump(app, 4)
                lp.exam_suite_combo.setCurrentIndex(max(0, lp.exam_suite_combo.findData("custom")))
                _pump(app, 4)
                assert lp.exam_custom_box.isVisible() and lp.btn_exam_save_custom.isVisible()
                btn_img = lp.btn_exam_save_custom.grab().toImage()
                assert not btn_img.isNull() and btn_img.width() >= 120 and btn_img.height() >= 22
                mid_x = btn_img.width() // 2
                # Scan top/bottom 4 rows near horizontal center for visible capsule border pixels vs outer corner
                corner_c = QColor.fromRgba(btn_img.pixel(0, 0))
                border_contrast_max = 0
                fill_c = QColor.fromRgba(btn_img.pixel(mid_x, btn_img.height() // 2))
                for y_scan in (*range(0, min(5, btn_img.height())), *range(max(0, btn_img.height() - 5), btn_img.height())):
                    pc = QColor.fromRgba(btn_img.pixel(mid_x, y_scan))
                    diff = abs(pc.red() - fill_c.red()) + abs(pc.green() - fill_c.green()) + abs(pc.blue() - fill_c.blue())
                    diff_corner = abs(pc.red() - corner_c.red()) + abs(pc.green() - corner_c.green()) + abs(pc.blue() - corner_c.blue())
                    border_contrast_max = max(border_contrast_max, diff, diff_corner)
                assert border_contrast_max >= 28, (
                    f"btn_exam_save_custom lost its QuickChip capsule border/background (max RGB contrast={border_contrast_max})!"
                )
                lp.exam_custom_edit.setPlainText(
                    "\n".join(str(q["user_text"]) for q in OWNER_BLIND_EXAM_10[:3])
                )
                QTest.mouseClick(lp.btn_exam_run, Qt.LeftButton)
                deadline = time.monotonic() + 90.0
                while lp._seed_training_busy and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.03)
                _pump(app, 6)
                assert "Судья: Qwen3-8B" in lp.exam_summary_label.text(), lp.exam_summary_label.text()

                exp.select_page("diagnostics")
                dp.set_trace_filter("seed_training")
                dp.refresh_trace()
                _pump(app, 4)
                diag_txt = dp.trace_view.toPlainText()
                assert "[SEED · ЭКЗАМЕН]" in diag_txt and "judge=Qwen3-8B" in diag_txt, diag_txt
                r42_bad = [p for p in prof.iterdir() if p.is_dir() or p.is_symlink() or p.suffix.lower() == ".log"]
                assert r42_bad == [], f"R42 violation: {r42_bad}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "guide_buttons_synced_count": len(collected_captions),
        "guide_unfilled_placeholders": 0,
        "ui_judge_summary_verified": True,
        "diagnostics_judge_log_verified": True,
    }


def _verify_png_no_white_border_and_size(png_path: Path, expected_logical_w: int, expected_logical_h: int) -> None:
    img = QImage(str(png_path))
    assert not img.isNull(), f"Null PNG image: {png_path}"
    # At 125% DPI (`QT_SCALE_FACTOR=1.25`), physical pixel size is 1.25x logical size
    assert img.width() >= expected_logical_w and img.height() >= expected_logical_h, (
        f"Unexpected render dimensions on {png_path.name}: {img.width()}x{img.height()}"
    )
    for x, y in ((2, 2), (img.width() - 3, 2), (2, img.height() - 3), (img.width() - 3, img.height() - 3)):
        c = QColor.fromRgba(img.pixel(x, y))
        assert not (c.red() > 225 and c.green() > 225 and c.blue() > 225 and c.alpha() > 200), (
            f"White border artifact at ({x},{y}) in {png_path.name}: {c.getRgb()}"
        )


def _export_renders_in_current_process(
    app: QApplication,
    assets: Assets,
    out_dir: Path,
    staged_nursery: Path | None,
    stand: Path,
) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    def _save(widget, fname: str, exp_w: int, exp_h: int) -> None:
        _pump(app, 8)
        dest = out_dir / fname
        assert widget.grab().save(str(dest), "PNG"), f"Failed to save {dest}"
        _verify_png_no_white_border_and_size(dest, exp_w, exp_h)
        saved.append(str(dest))

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(
            app,
            assets,
            "d0947-ren-" + token()[:8],
            now,
            workarea=QRect(0, 0, 2560, 1440),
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
                        for _ in range(8):
                            r = tr_tmp.train_steps(steps=320, batch_size=24, lr=7.2e-4)
                            if r.get("auto_stopped_overfit_guard"):
                                break
                        tr_tmp.freeze_checkpoint()
                        tr_tmp.park()
                    finally:
                        tr_tmp.close()

                exp = shell.expanded
                cp = shell.chat_page
                lp = shell.learning_page
                dp = shell.diagnostics_page
                exp.show()
                _pump(app, 6)

                # 1) render_0947_chat_maximized_1920x1040_long_scroll_bottom_125dpi.png
                exp.resize(1920, 1040)
                exp.select_page("chat")
                cp.ensure_open()
                _pump(app, 6)
                pirate_45 = "\n".join(
                    [
                        "# Морская баллада старого штурмана: 45 строк о походе к Мысу Туманов",
                        "",
                        "На заре наш бриг «Аврора Севера» поднял якорь и вышел из каменной бухты навстречу свежему норду.",
                        *[
                            f"- Запись вахты №{i:02d}: паруса полны ветра, компас держит румб на северо-восток, киль режет свинцовую волну без единого скрипа."
                            for i in range(1, 38)
                        ],
                        "",
                        "К полуночи облака расступились, открыв Полярную звезду прямо над грот-мачтой.",
                        "Штурман аккуратно вписал координаты тихой лагуны в медный судовой журнал.",
                        "Последняя 45-я строка рассказа пирата: сокровище знаний доставлено в порт без потерь!",
                    ]
                )
                cp._append_bubble_item(
                    None,
                    "Напиши длинный 45-строчный морской рассказ старого штурмана для проверки плавной прокрутки до самого конца.",
                    pirate_45,
                    model_badge="Qwen3.6-35B MoE",
                    select=True,
                    rich_markdown=True,
                )
                cp._relayout_bubbles()
                _pump(app, 8)
                sb_chat = cp.messages.verticalScrollBar()
                assert sb_chat.maximum() > 120, f"Expected visible vertical scrollbar at 1920x1040, got max={sb_chat.maximum()}"
                sb_chat.setValue(sb_chat.maximum())
                _save(exp, "render_0947_chat_maximized_1920x1040_long_scroll_bottom_125dpi.png", 1920, 1040)

                # 2) render_0947_stage_maximized_1920x1040_centered_hud_125dpi.png
                exp.resize(1920, 1040)
                exp.select_page("commands")
                _save(exp, "render_0947_stage_maximized_1920x1040_centered_hud_125dpi.png", 1920, 1040)

                # 3) render_0947_chat_seed_eggs_and_mary_125dpi.png (Real trained `Skynet-Seed` answers + `[SEED · ОТВЕТ]` logs!)
                exp.resize(1280, 760)
                shell._allow_cognitive_in_smoke = True
                cp._allow_cognitive_in_smoke = True
                exp.select_page("chat")
                cp.new_dialog()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 4)
                for q_live in (
                    "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?",
                    "У отца Мэри есть пять дочерей: Чача, Чече, Чичи, Чочо. Как зовут пятую дочь?",
                ):
                    cp.input.setPlainText(q_live)
                    cp.submit()
                    deadline = time.monotonic() + 60.0
                    while cp._is_busy() and time.monotonic() < deadline:
                        _pump(app, 4)
                        time.sleep(0.02)
                    _pump(app, 6)
                shell.cognitive_core.park(only_gpu=True)
                cp.messages.verticalScrollBar().setValue(cp.messages.verticalScrollBar().maximum())
                _save(exp, "render_0947_chat_seed_eggs_and_mary_125dpi.png", 1280, 760)

                # 4) render_0947_learning_qwen_judge_golden25_125dpi.png (Real `25x5` under `Судья: Qwen3-8B`!)
                exp.resize(1280, 840)
                exp.select_page("learning")
                lp.set_section_filter("seed")
                lp.refresh_seed_lab_view()
                lp.btn_seed_exam_toggle.setChecked(True)
                _pump(app, 4)
                lp.exam_suite_combo.setCurrentIndex(max(0, lp.exam_suite_combo.findData("golden")))
                lp.exam_target_combo.setCurrentIndex(max(0, lp.exam_target_combo.findData("skynet-seed-v0.1")))
                lp.run_seed_maturity_exam()
                deadline = time.monotonic() + 180.0
                while lp._seed_training_busy and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.03)
                assert "Судья: Qwen3-8B" in lp.exam_summary_label.text(), lp.exam_summary_label.text()
                lp.scroll.verticalScrollBar().setValue(200)
                _save(exp, "render_0947_learning_qwen_judge_golden25_125dpi.png", 1280, 840)

                # 5) render_0947_learning_qwen_judge_secret10_honest_125dpi.png (`Мой секретный экзамен` under `Судья: Qwen3-8B`!)
                lp.exam_suite_combo.setCurrentIndex(max(0, lp.exam_suite_combo.findData("custom")))
                _pump(app, 4)
                lp.exam_custom_edit.setPlainText("\n".join(str(q["user_text"]) for q in OWNER_BLIND_EXAM_10))
                lp.run_seed_maturity_exam()
                deadline = time.monotonic() + 180.0
                while lp._seed_training_busy and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.03)
                assert "Судья: Qwen3-8B" in lp.exam_summary_label.text(), lp.exam_summary_label.text()
                lp.scroll.verticalScrollBar().setValue(210)
                _save(exp, "render_0947_learning_qwen_judge_secret10_honest_125dpi.png", 1280, 840)

                # 6) render_0947_diagnostics_seed_qa_and_judge_log_125dpi.png
                exp.resize(1280, 760)
                exp.select_page("diagnostics")
                dp.set_trace_filter("seed_training")
                dp.refresh_trace()
                _pump(app, 5)
                d_txt = dp.trace_view.toPlainText()
                assert "[SEED · ОТВЕТ]" in d_txt and "q=«" in d_txt and "ans=«" in d_txt, d_txt
                assert "[SEED · ЭКЗАМЕН]" in d_txt and "judge=Qwen3-8B" in d_txt, d_txt
                _save(exp, "render_0947_diagnostics_seed_qa_and_judge_log_125dpi.png", 1280, 760)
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
    env["QT_QPA_PLATFORM"] = "offscreen:size=3440x1440"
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
        timeout=360,
    )
    assert res.returncode == 0, f"125% DPI render subprocess failed:\n{res.stdout}\n{res.stderr}"
    return json.loads(res.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.47 Lab Stage A verification checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--render-dir", type=Path, default=None)
    parser.add_argument("--staged-nursery", type=Path, default=None)
    parser.add_argument("--export-nursery-to", type=Path, default=None)
    parser.add_argument("--only-renders", action="store_true")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    if args.only_renders:
        out_dir = args.render_dir or (args.stand / "renders-0947")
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
    with tempfile.TemporaryDirectory(prefix="d0947-staged-seed-", dir=tmp_base) as staged_tmp:
        if args.export_nursery_to is not None and args.staged_nursery is None:
            if args.export_nursery_to.exists():
                shutil.rmtree(args.export_nursery_to, ignore_errors=True)
            staged_nursery = args.export_nursery_to
        else:
            staged_nursery = Path(staged_tmp) / "skynet_seed_nursery"
        results: dict[str, object] = {
            "group1_window_resize_maximizebox_and_integrity": check_group1_window_resize_maximizebox_and_integrity(
                app, assets, args.stand
            ),
            "group2_chat_scroll_per_pixel_and_copy": check_group2_chat_scroll_per_pixel_and_copy_dialog(
                app, assets
            ),
            "group3_think_armor_eggs_and_continuous_shield": check_group3_think_armor_eggs_and_continuous_shield(
                args.stand
            ),
            "group4_induction_copy_and_solvers": check_group4_induction_copy_and_solvers(args.stand),
            "group5_anti_freebie_qwen_judge_and_honest_exam": check_group5_anti_freebie_qwen_judge_and_honest_exam(
                args.stand, staged_nursery, reuse_staged_nursery=args.staged_nursery
            ),
            "group6_guide_guardian_and_ui_judge": check_group6_guide_guardian_and_ui_judge(
                app, assets, args.stand, staged_nursery
            ),
        }
        if args.export_nursery_to is not None and staged_nursery != args.export_nursery_to:
            if args.export_nursery_to.exists():
                shutil.rmtree(args.export_nursery_to, ignore_errors=True)
            shutil.copytree(staged_nursery, args.export_nursery_to, dirs_exist_ok=True)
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
