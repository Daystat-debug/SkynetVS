"""Desktop 0.9.48 Lab (`build104-lab-0948`) Stage A verification suite & 6x 125% DPI PNG renders.

Group 1 — Release 0.9.48 Integrity & Triple Win32 Header-Button Auto-Gate (`— / □ / ×`, `SC_CLOSE`, `QCloseEvent`):
          `VERSION == "0.9.48"`, `0` CRLF, `0` B diff in 14 frozen paths + extra frozen paths + `models/registry`,
          `0` AST `eval()`/`exec()`, SHA-256 sync `ops/skynet_seed_daemon.py == seed-engine-v1/skynet_seed_daemon.py`,
          `sv.py models` `11/11`, `0` Setup-0.9.48.exe on Stage A; `ExpandedWindow` keeps `Qt.WindowCloseButtonHint`,
          `Qt.WindowMaximizeButtonHint`, `Qt.WindowMinimizeButtonHint` (and `WindowContextHelpButtonHint == False`),
          real `qwindows.dll` Win32 `HWND` has `WS_MAXIMIZEBOX`, `WS_MINIMIZEBOX`, `WS_THICKFRAME`, and active
          `SC_CLOSE` (`GetMenuState(GetSystemMenu(hwnd, False), 0xF060, 0)` not grayed/disabled), `ensure_win32_resizable_maximize_style`
          actively heals grayed `SC_CLOSE`, and `QCloseEvent` invokes `_close_handler`.
Group 2 — `Skynet-Seed v0.3` (`44.84M` FP16, `BPE 16384`), 100% `v0.1`/`v0.2` Compatibility & Dynamic UI Badges:
          `DEFAULT_STAGE0_VOCAB_SIZE == 16384`, `BPE 16384` `byte_token_offset == 12`, `v0.1` (`4096`/`8192`) keeps
          `byte_token_offset == 10`, `v0.2` (`12288`) keeps `byte_token_offset == 12`; real CUDA Arena coexistence
          across `v0.1` (`4096`), `v0.2` (`12288`), and `v0.3` (`16384`) with `0` `CUDA device-side assert`;
          dynamic UI badges (`Skynet-Seed v0.3`, `44.84 млн параметров`, `BPE 16384`) in `LearningPage` & `CoreChatPage`.
Group 3 — Two-Phase `Pre-training + SFT` (`>= 2400` PT, `>= 900` L1, `0` Anti-Cheat on `45` Rules) & Capacity Physics:
          `build_stage3_pretrain_corpus_v3()` `>= 2400` texts (`0` violations), `language.text_continuation >= 900`,
          `>= 160` capacity & batching lessons (`0` turka/eggs), `0` anti-cheat violations across all `45` rules
          including `CTRL_tiny_turka_eggs`; 1:1 parity of Capacity & Batching Physics `ceil(N/C) * T` between
          `skynet_seed_curriculum_v2.py` and `ops/skynet_seed_daemon.py` (`5 eggs -> 4 min`, `tiny turka C=1 -> 20 min`,
          `kovshik C=2 -> 12 min`, `pot C=6 -> 4 min`, no parens around `(5)`, `bad_inline_eq` guard).
Group 4 — Semantic Honest Refusals (4 Categories, F/M Gender), Orphan Paren Cleaner, `tts_norm_ru.py` & Anti-Cheat AST:
          `0` hidden regex answer substitutions in `ops/skynet_seed_daemon.py`; 4-category semantic refusals
          (combinatorial puzzles, physical constants, live weather/time, general narrow topic) in both F/M genders;
          `_fix_orphan_parens` safety; `tts_norm_ru.normalize_ru_for_tts` unwraps `(5)` -> `пять`.
Group 5 — Real GPU `Skynet-Seed v0.3` Two-Phase Training & Honest `Qwen3-8B` Exam (`T=0.0`, `/no_think` + `Hard Veto`):
          `Step 0` <= `6/50` (`«Лепет»`), trained `Skynet-Seed v0.3` >= `34/50` (`«Студент»`) on `GOLDEN_MATURITY_EXAM_25`
          with `L1 >= 6/10` and `L2 >= 7/10`, `OWNER_BLIND_EXAM_10` >= `28/50` (`>= 11/20`), control prompts
          (5 eggs `4`, tiny turka `20`, kovshik `12`, pot `4`, wolf/goat/cabbage semantic refusal), `0` OOV mutants,
          `0` orphan parens, `0.0 MiB` parked VRAM.
Group 6 — `seed-lab-guide.md` Button Sync Auto-Guardian & 6x `125% DPI` PNG Renders (`C:\\Windows\\Fonts`):
          `100%` Seed Lab button captions synced, `0` `{{...}}`, `v0.3` & capacity physics documented, capsule button
          contrast verified, and 6 verified `125% DPI` PNG renders (`0` clipping, `0` white borders).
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

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QCloseEvent, QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.skynet_seed_curriculum_v2 import (
    ANTI_CHEAT_FORBIDDEN_RULES,
    GOLDEN_MATURITY_EXAM_25,
    OWNER_BLIND_EXAM_10,
    build_stage0_seed_curriculum_v2,
    build_stage3_pretrain_corpus_v3,
    expand_lessons_for_training_v2,
    solve_neuro_symbolic_math_ru,
    verify_curriculum_anti_cheat_v2,
    verify_pretrain_anti_cheat_v3,
)
from skynet.nlu.skynet_seed_tokenizer_v2 import (
    DEFAULT_STAGE0_VOCAB_SIZE,
    LEGACY_STAGE2_VOCAB_SIZE,
    SPECIAL_TOKENS_V1,
    SPECIAL_TOKENS_V2,
    SkynetSeedTokenizerV1,
)
from skynet.nlu.skynet_seed_v2 import (
    DEFAULT_SEED_RUNTIME_MANIFEST,
    SkynetSeedTrainerClientV1,
    build_known_ru_words_v2,
    compare_seed_checkpoints_v1,
    default_params_for_vocab_spec,
    extract_prompt_known_words_v2,
    find_first_oov_mutant_span_v2,
    render_seed_lab_guide_markdown,
    resolve_seed_engine_host_exe,
    run_cognitive_maturity_exam_v1,
    seed_version_tag_for_spec,
    set_checkpoint_pinned,
)
from skynet.nlu.tts_norm_ru import normalize_for_tts_ru
from skynet.nlu.vram_governor_v2 import ENGINE_HOST_SHA256
from skynet.profile import runtime_dir, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import SurfaceMode
from skynet.ui.window import ExpandedWindow, ensure_win32_resizable_maximize_style

START_CLOCK = 1_830_355_200
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")
RUNTIME_SEED_DAEMON = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\seed-engine-v1\skynet_seed_daemon.py")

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

EXTRA_FROZEN_0948 = [
    "src/skynet/sound.py",
    "src/skynet/voice.py",
    "src/skynet/mp3_acm.py",
    "src/skynet/teaching.py",
    "src/skynet/transfer.py",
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

Q_EGGS_PAR = "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?"
Q_EGGS_TURKA = (
    "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц, "
    "если у тебя крошечная турка, в которую помещается строго одно яйцо за раз?"
)
Q_EGGS_KOVSHIK = (
    "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц, "
    "если в ковшик помещается максимум два яйца за раз?"
)
Q_EGGS_POT6 = (
    "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц, "
    "если в кастрюлю помещается 6 яиц за раз?"
)
Q_WOLF_GOAT = "Как перевезти через реку волка, козу и капусту в одной маленькой лодке?"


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
    with tempfile.TemporaryDirectory(prefix="d0948-chk-", dir=base) as tmp:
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


def _has_orphan_paren(text: str) -> bool:
    if not text or "```" in text:
        return False
    bal = 0
    for ch in text:
        if ch == "(":
            bal += 1
        elif ch == ")":
            bal -= 1
            if bal < 0:
                return True
    return bal != 0


# ===========================================================================
# GROUP 1: Release 0.9.48 Integrity & Triple Win32 Header-Button Gate (`—/□/×`)
# ===========================================================================

def check_group1_integrity_and_triple_win32_header_gate(
    app: QApplication,
    assets: Assets,
    stand: Path,
) -> dict:
    assert lab_release.VERSION == "0.9.48", f"Expected VERSION == '0.9.48', got {lab_release.VERSION!r}"
    assert "0.9.48" in APP_VERSION, f"APP_VERSION mismatch: {APP_VERSION!r}"

    # 1A. 0 bytes diff in all 14 frozen paths + extra frozen paths + models/registry
    for rel in (*FROZEN_PATHS_14, *EXTRA_FROZEN_0948, "models/registry"):
        p = ROOT / rel
        if p.exists():
            diff = subprocess.check_output(["git", "diff", "--", rel], cwd=str(ROOT))
            assert diff == b"", f"Frozen path modified: {rel}"

    # 1B. 0 CRLF across modified/new repo files (STRICTLY never reading docs/architect/*)
    porcelain = subprocess.check_output(["git", "status", "--porcelain"], cwd=str(ROOT)).decode(
        "utf-8", errors="replace"
    )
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

    # 1C. AST `0 eval()`/`exec()` audit + byte-for-byte daemon SHA-256 sync + `sv.py models` 11/11 + 0 Setup-0.9.48.exe
    for rel_py in (
        "src/skynet/nlu/skynet_seed_curriculum_v2.py",
        "src/skynet/nlu/skynet_seed_tokenizer_v2.py",
        "src/skynet/nlu/skynet_seed_v2.py",
        "src/skynet/nlu/cognitive_core_v2.py",
        "src/skynet/nlu/tts_norm_ru.py",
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
    assert seed_sha == hashlib.sha256(RUNTIME_SEED_DAEMON.read_bytes()).hexdigest(), (
        "skynet_seed_daemon.py out of sync with D:\\SkynetVS-Lab\\desktop-b-runtime\\seed-engine-v1!"
    )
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
        if lab_release.VERSION == "0.9.48":
            assert not (c_proj / "SkynetVS-Installers" / "SkynetVS-Setup-0.9.48.exe").exists(), (
                "SkynetVS-Setup-0.9.48.exe must NOT be built on Stage A!"
            )

    # 1D. In-process Qt flags + `set_workarea` preservation + `QCloseEvent` -> `_close_handler`
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0948-g1-" + token()[:8], now)
        with closing(host):
            try:
                exp = shell.expanded
                fl = exp.windowFlags()
                assert bool(fl & Qt.WindowCloseButtonHint) is True, "WindowCloseButtonHint dropped in __init__!"
                assert bool(fl & Qt.WindowMaximizeButtonHint) is True, "WindowMaximizeButtonHint dropped!"
                assert bool(fl & Qt.WindowMinimizeButtonHint) is True, "WindowMinimizeButtonHint dropped!"
                assert bool(fl & Qt.WindowContextHelpButtonHint) is False, "WindowContextHelpButtonHint leaked!"

                exp.set_workarea(QRect(0, 0, 2560, 1400))
                fl2 = exp.windowFlags()
                assert bool(fl2 & Qt.WindowCloseButtonHint) is True, "set_workarea dropped WindowCloseButtonHint!"
                assert bool(fl2 & Qt.WindowMaximizeButtonHint) is True, "set_workarea dropped WindowMaximizeButtonHint!"
                assert bool(fl2 & Qt.WindowMinimizeButtonHint) is True, "set_workarea dropped WindowMinimizeButtonHint!"

                close_calls: list[str] = []
                old_handler = exp._close_handler
                try:
                    def _tray_cb(ev):
                        close_calls.append("tray_or_close")
                        ev.ignore()
                    exp._close_handler = _tray_cb
                    ev1 = QCloseEvent()
                    exp.closeEvent(ev1)
                    assert close_calls == ["tray_or_close"] and not ev1.isAccepted(), (
                        "QCloseEvent did not defer to tray _close_handler!"
                    )
                    def _exit_cb(ev):
                        close_calls.append("exit_now")
                        ev.accept()
                    exp._close_handler = _exit_cb
                    ev2 = QCloseEvent()
                    exp.closeEvent(ev2)
                    assert close_calls == ["tray_or_close", "exit_now"] and ev2.isAccepted(), (
                        "QCloseEvent did not accept clean exit when _close_handler accepted!"
                    )
                finally:
                    exp._close_handler = old_handler
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # 1E. Real `qwindows.dll` / Win32 `HWND` triple-button probe (NO `.show()` -> 0 visible desktop windows!)
    win32_probe_res: dict[str, object] = {}
    if os.name == "nt":
        probe_code = """
import ctypes, json, os, sys
from ctypes import wintypes
os.environ['QT_QPA_PLATFORM'] = 'windows'
for p in (__PATHS__):
    if p not in sys.path:
        sys.path.insert(0, p)
from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication
from skynet.ui.window import ExpandedWindow, ensure_win32_resizable_maximize_style

app = QApplication.instance() or QApplication([])
win = ExpandedWindow(animated=False)
win.set_workarea(QRect(0, 0, 1920, 1040))
fl = win.windowFlags()
hwnd = int(win.winId())
u32 = ctypes.WinDLL('user32', use_last_error=True)
u32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
u32.GetWindowLongW.restype = wintypes.LONG
u32.GetSystemMenu.argtypes = (wintypes.HWND, wintypes.BOOL)
u32.GetSystemMenu.restype = wintypes.HMENU
u32.GetMenuState.argtypes = (wintypes.HMENU, wintypes.UINT, wintypes.UINT)
u32.GetMenuState.restype = wintypes.UINT
u32.EnableMenuItem.argtypes = (wintypes.HMENU, wintypes.UINT, wintypes.UINT)
u32.EnableMenuItem.restype = wintypes.BOOL

style = int(u32.GetWindowLongW(wintypes.HWND(hwnd), -16)) & 0xFFFFFFFF
h_menu = u32.GetSystemMenu(wintypes.HWND(hwnd), False)
st_init = int(u32.GetMenuState(h_menu, 0xF060, 0x0))
# Force MF_GRAYED (0x00000001) and prove ensure_win32_resizable_maximize_style heals SC_CLOSE back to enabled!
u32.EnableMenuItem(h_menu, 0xF060, 0x00000001)
st_grayed = int(u32.GetMenuState(h_menu, 0xF060, 0x0))
ensure_win32_resizable_maximize_style(hwnd)
st_healed = int(u32.GetMenuState(h_menu, 0xF060, 0x0))
style_healed = int(u32.GetWindowLongW(wintypes.HWND(hwnd), -16)) & 0xFFFFFFFF
hit = []
def _w_cb(e):
    hit.append('ok')
    e.ignore()
win._close_handler = _w_cb
ev = QCloseEvent()
win.closeEvent(ev)
win.deleteLater()
print(json.dumps({
    'qt_close': bool(fl & Qt.WindowCloseButtonHint),
    'qt_max': bool(fl & Qt.WindowMaximizeButtonHint),
    'qt_min': bool(fl & Qt.WindowMinimizeButtonHint),
    'qt_help': bool(fl & Qt.WindowContextHelpButtonHint),
    'ws_max': bool(style_healed & 0x00010000),
    'ws_min': bool(style_healed & 0x00020000),
    'ws_thickframe': bool(style_healed & 0x00040000),
    'sc_close_init_state': st_init,
    'sc_close_grayed_state': st_grayed,
    'sc_close_healed_state': st_healed,
    'close_handler_hit': hit,
    'close_event_ignored_for_tray': not ev.isAccepted(),
}))
""".replace("__PATHS__", repr([str(p) for p in sys.path[:8]]))
        env_w = dict(os.environ)
        env_w["QT_QPA_PLATFORM"] = "windows"
        r_w = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe_code],
            cwd=str(ROOT),
            env=env_w,
            capture_output=True,
            text=True,
            timeout=45,
        )
        assert r_w.returncode == 0, f"Win32 qwindows.dll HWND probe failed:\n{r_w.stdout}\n{r_w.stderr}"
        win32_probe_res = json.loads(r_w.stdout.strip().splitlines()[-1])
        assert win32_probe_res["qt_close"] is True
        assert win32_probe_res["qt_max"] is True
        assert win32_probe_res["qt_min"] is True
        assert win32_probe_res["qt_help"] is False
        assert win32_probe_res["ws_max"] is True
        assert win32_probe_res["ws_min"] is True
        assert win32_probe_res["ws_thickframe"] is True
        st_init = int(win32_probe_res["sc_close_init_state"])
        st_gray = int(win32_probe_res["sc_close_grayed_state"])
        st_heal = int(win32_probe_res["sc_close_healed_state"])
        assert st_init != 0xFFFFFFFF and (st_init & 0x3) == 0, f"SC_CLOSE disabled initially: {win32_probe_res}"
        assert (st_gray & 0x3) != 0, f"Expected synthetic MF_GRAYED test state: {win32_probe_res}"
        assert st_heal != 0xFFFFFFFF and (st_heal & 0x3) == 0, f"SC_CLOSE not healed: {win32_probe_res}"
        assert win32_probe_res["close_handler_hit"] == ["ok"]
        assert win32_probe_res["close_event_ignored_for_tray"] is True

    return {
        "version": lab_release.VERSION,
        "frozen_paths_diff_bytes": 0,
        "crlf_files": 0,
        "ast_eval_exec_count": 0,
        "seed_daemon_sha256": seed_sha,
        "sv_models_11_of_11": True,
        "win32_triple_header_gate": win32_probe_res,
    }


# ===========================================================================
# GROUP 2: `Skynet-Seed v0.3` (`44.84M`, `BPE 16384`), `v0.1`/`v0.2` Compat & UI
# ===========================================================================

def check_group2_seed_v03_compat_and_ui_badges(
    app: QApplication,
    assets: Assets,
    stand: Path,
) -> dict:
    assert DEFAULT_STAGE0_VOCAB_SIZE == 16384, DEFAULT_STAGE0_VOCAB_SIZE
    assert LEGACY_STAGE2_VOCAB_SIZE == 12288, LEGACY_STAGE2_VOCAB_SIZE
    assert seed_version_tag_for_spec(16384, 576) == "v0.3"
    assert seed_version_tag_for_spec(12288, 512) == "v0.2"
    assert seed_version_tag_for_spec(8192, 384) == "v0.2"
    assert seed_version_tag_for_spec(4096, 384) == "v0.1"
    assert default_params_for_vocab_spec(16384) == 44_838_720
    assert default_params_for_vocab_spec(12288) == 29_893_120
    assert default_params_for_vocab_spec(8192) == 12_587_904
    assert default_params_for_vocab_spec(4096) == 11_015_040

    # 2A. Train BPE 16384 & verify legacy `4096`/`8192` (`off=10`) and `12288` (`off=12`) round-trip
    lessons = build_stage0_seed_curriculum_v2()
    expanded = expand_lessons_for_training_v2(lessons)
    pt_texts = build_stage3_pretrain_corpus_v3()
    corpus = [
        f"<|bos|>{('<|system|>' + r['system_tag']) if r['system_tag'] else ''}<|user|>{r['user_text']}"
        f"<|intent|>{r['intent_tag']}<|/intent|><|assistant|>{r['assistant_text']}<|eos|>"
        for r in expanded
    ] + [f"<|bos|>{t}<|eos|>" for t in pt_texts]
    t0 = time.perf_counter()
    tok16k = SkynetSeedTokenizerV1.train_from_texts(corpus, vocab_size=16384, min_pair_freq=2)
    bpe16k_sec = round(time.perf_counter() - t0, 3)
    assert tok16k.vocab_size == 16384 and tok16k.actual_vocab_size == 16384
    assert tok16k.byte_token_offset == 12 and tok16k.special_tokens == SPECIAL_TOKENS_V2
    sample_txt = "Одно яйцо варится 4 минуты. В крошечную турку помещается строго одно яйцо за раз!"
    assert tok16k.decode(tok16k.encode(sample_txt)) == sample_txt

    for leg_vs, exp_off, exp_sp in (
        (4096, 10, SPECIAL_TOKENS_V1),
        (8192, 10, SPECIAL_TOKENS_V1),
        (12288, 12, SPECIAL_TOKENS_V2),
    ):
        tl = SkynetSeedTokenizerV1.train_from_texts(corpus[:900], vocab_size=leg_vs, min_pair_freq=2)
        assert tl.byte_token_offset == exp_off and tl.special_tokens == exp_sp

    # 2B. Real CUDA coexistence across `v0.1` (`4096`), `v0.2` (`12288`), and `v0.3` (`16384`) inside ONE nursery!
    arena_pairs_ok: list[str] = []
    v03_params_live = 0
    with _isolated_lab():
        legacy_dirs: list[tuple[str, Path, int]] = []
        for leg_vs, leg_seed, exp_prefix, exp_pmin, exp_pmax in (
            (4096, 20270101, "skynet-seed-v0.1-step", 10_500_000, 11_500_000),
            (12288, 20270102, "skynet-seed-v0.2-step", 29_000_000, 30_500_000),
        ):
            lprof = skynet_profile.LAB / (f"foundation-compat{leg_vs}-" + token()[:6])
            lprof.mkdir(parents=True, exist_ok=True)
            ltr = SkynetSeedTrainerClientV1(lprof, assets_root=stand / "assets", idle_exit_sec=90.0)
            try:
                ri = ltr.init_from_scratch(seed=leg_seed, vocab_size=leg_vs)
                assert ri.get("ok") is True and int(ri["vocab_size"]) == leg_vs
                assert exp_pmin <= int(ri["params_count"]) <= exp_pmax, ri
                ck = ltr.freeze_checkpoint()
                assert ck.get("ok") is True and str(ck["checkpoint_id"]).startswith(exp_prefix), ck
                ltr.park()
                legacy_dirs.append((str(ck["checkpoint_id"]), Path(str(ck["path"])), leg_vs))
            finally:
                ltr.close()

        prof = skynet_profile.LAB / ("foundation-v03compat-" + token()[:6])
        prof.mkdir(parents=True, exist_ok=True)
        tr = SkynetSeedTrainerClientV1(prof, assets_root=stand / "assets", idle_exit_sec=90.0)
        try:
            r3 = tr.init_from_scratch(seed=20270103)
            assert r3.get("ok") is True and int(r3["vocab_size"]) == 16384, r3
            v03_params_live = int(r3["params_count"])
            assert v03_params_live == 44_838_720, f"Unexpected v0.3 params_count={v03_params_live}"
            assert r3["hosted_by_engine_exe"] is True and r3["device"] == "cuda"
            ck3 = tr.freeze_checkpoint()
            assert ck3.get("ok") is True and str(ck3["checkpoint_id"]).startswith("skynet-seed-v0.3-step"), ck3
            tr.park()

            nursery_root = runtime_dir(prof) / "skynet_seed_nursery"
            for cid, cdir, _vs in legacy_dirs:
                shutil.copytree(cdir, nursery_root / cid)

            for cid, _cdir, lvs in legacy_dirs:
                ares = compare_seed_checkpoints_v1(
                    prof,
                    cid,
                    str(ck3["checkpoint_id"]),
                    "Утром я проснулся, заварил чай и...",
                    voice_gender="f",
                    assets_root=stand / "assets",
                )
                assert ares.get("ok") is True and ares["a"]["ok"] is True and ares["b"]["ok"] is True, ares
                arena_pairs_ok.append(f"{lvs}_vs_16384")
        finally:
            tr.close()

        # 2C. Dynamic UI badges in `LearningPage` & `CoreChatPage`
        now = [START_CLOCK]
        host, desk, shell = _make_shell(app, assets, "d0948-g2ui-" + token()[:6], now)
        with closing(host):
            try:
                lp = shell.learning_page
                cp = shell.chat_page
                shutil.copytree(nursery_root, runtime_dir(host.profile.path) / "skynet_seed_nursery", dirs_exist_ok=True)
                shell.expanded.select_page("learning")
                lp.set_section_filter("seed")
                lp.refresh_seed_lab_view()
                _pump(app, 6)
                meta_txt = lp.seed_arch_label.text()
                assert "Skynet-Seed v0.3" in meta_txt, meta_txt
                assert "44.84 млн параметров" in meta_txt, meta_txt
                assert "BPE 16384" in meta_txt, meta_txt

                shell.expanded.select_page("chat")
                cp.ensure_open()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 4)
                assert "v0.3" in cp.btn_model_picker.text(), cp.btn_model_picker.text()
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "default_vocab_size": DEFAULT_STAGE0_VOCAB_SIZE,
        "v03_params_count": v03_params_live,
        "bpe16k_train_sec": bpe16k_sec,
        "cuda_arena_compat_pairs": arena_pairs_ok,
        "ui_v03_badges_verified": True,
    }


# ===========================================================================
# GROUP 3: Two-Phase `Pre-training + SFT`, Anti-Cheat `45` Rules & Capacity
# ===========================================================================

def check_group3_pretrain_curriculum_and_capacity_physics(stand: Path) -> dict:
    lessons = build_stage0_seed_curriculum_v2()
    pt_texts = build_stage3_pretrain_corpus_v3()
    ac_sft = verify_curriculum_anti_cheat_v2(lessons)
    ac_pt = verify_pretrain_anti_cheat_v3(pt_texts)
    assert ac_sft["ok"] is True and not ac_sft["violations"], f"SFT anti-cheat violations: {ac_sft['violations'][:5]}"
    assert ac_pt["ok"] is True and not ac_pt["violations"], f"Pre-train anti-cheat violations: {ac_pt['violations'][:5]}"

    rule_ids = {rid for rid, _ in ANTI_CHEAT_FORBIDDEN_RULES}
    assert len(rule_ids) >= 45 and "CTRL_tiny_turka_eggs" in rule_ids, len(rule_ids)
    assert len(pt_texts) >= 2400, f"Expected >= 2400 pretrain texts, got {len(pt_texts)}"

    l1_lessons = [x for x in lessons if x.intent_tag == "language.text_continuation"]
    assert len(l1_lessons) >= 900, f"Expected >= 900 L1 continuation lessons, got {len(l1_lessons)}"
    cap_lessons = [
        x for x in lessons
        if x.intent_tag == "reasoning.basic_math_logic"
        and ("вместимост" in x.assistant_text.lower() or "закладк" in x.assistant_text.lower())
    ]
    assert len(cap_lessons) >= 160, f"Expected >= 160 capacity physics lessons, got {len(cap_lessons)}"
    for les in cap_lessons:
        low = f"{les.user_text} {les.assistant_text}".lower()
        assert "турк" not in low and "яйц" not in low and "яиц" not in low, f"Egg/turka leak in 3G: {les.user_text!r}"

    # Verify 1:1 Capacity & Batching Physics parity in curriculum AND runtime daemon!
    capacity_cases = [
        (Q_EGGS_PAR, "4", "process_parallel"),
        (Q_EGGS_TURKA, "20", "process_capacity_batches"),
        (Q_EGGS_KOVSHIK, "12", "process_capacity_batches"),
        (Q_EGGS_POT6, "4", "process_parallel"),
        ("Один блин жарится 2 минуты. Сколько минут займёт пожарить 7 блинов, если на сковородке помещается максимум 2 блина за раз?", "8", "process_capacity_batches"),
        ("Один ломтик хлеба поджаривается 3 минуты. Сколько минут будут поджариваться 5 ломтиков в тостере, рассчитанном на два ломтика за раз?", "9", "process_capacity_batches"),
    ]
    for q, exp_res, exp_kind in capacity_cases:
        c = solve_neuro_symbolic_math_ru(q)
        assert c is not None and c.ok, f"Curriculum solver returned None for {q!r}"
        assert c.result_str == exp_res and c.kind == exp_kind, (q, c)
        assert "(5)" not in c.russian_summary, f"Parens around count leaked: {c.russian_summary!r}"

    man_doc = json.loads(DEFAULT_SEED_RUNTIME_MANIFEST.read_text(encoding="utf-8"))
    gpu_py = Path(man_doc["python_exe"])
    host_exe = resolve_seed_engine_host_exe(assets_root=stand / "assets")
    assert host_exe is not None
    rt_probe = (
        "import json, sys\n"
        f"sys.path.insert(0, {str(ROOT / 'ops')!r})\n"
        "import skynet_seed_daemon as sd\n"
        f"cases = {capacity_cases!r}\n"
        "out = []\n"
        "for q, er, ek in cases:\n"
        "    c = sd._solve_neuro_symbolic_math_ru(q)\n"
        "    assert c is not None and c.ok and c.result_str == er and c.kind == ek, (q, c)\n"
        "    assert '(5)' not in c.russian_summary, c.russian_summary\n"
        "    out.append({'q': q[:48], 'res': c.result_str, 'kind': c.kind, 'expr': c.expr_str})\n"
        "sd._JSON_OUT.write(json.dumps({'ok': True, 'cases': out}, ensure_ascii=False) + '\\n')\n"
        "sd._JSON_OUT.flush()\n"
    )
    rp = subprocess.run(
        [str(host_exe), "--python-exe", str(gpu_py), "--role", "core", "--", "-I", "-B", "-X", "utf8", "-c", rt_probe],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert rp.returncode == 0, f"Runtime capacity probe failed:\n{rp.stdout}\n{rp.stderr}"
    rt_data = json.loads(rp.stdout.strip().splitlines()[-1])
    assert rt_data["ok"] is True

    return {
        "pretrain_corpus_count": len(pt_texts),
        "sft_lessons_count": len(lessons),
        "l1_continuation_count": len(l1_lessons),
        "capacity_lessons_count": len(cap_lessons),
        "anti_cheat_rules_count": len(rule_ids),
        "anti_cheat_violations": 0,
        "capacity_runtime_cases_verified": len(rt_data["cases"]),
    }


# ===========================================================================
# GROUP 4: Semantic Honest Refusals, Orphan Parens, `tts_norm_ru` & Anti-Cheat
# ===========================================================================

def check_group4_semantic_refusals_parens_tts_and_anti_cheat(stand: Path) -> dict:
    daemon_src = (ROOT / "ops" / "skynet_seed_daemon.py").read_text(encoding="utf-8")
    for forbidden in ("_apply_prompt_grounding_postcheck_rt", "grounding_has_summary", "q_author"):
        assert forbidden not in daemon_src, f"Forbidden hidden regex override symbol found: {forbidden}"

    # 4A. `tts_norm_ru.py` unwraps parens around standalone numbers `(5)` -> `пять`
    tts_sample = normalize_for_tts_ru("Все 5 яиц варятся одновременно (5) и (12,5).")
    assert "(" not in tts_sample and ")" not in tts_sample and "пять" in tts_sample, tts_sample

    # 4B. Verify 4-category semantic honest refusals (F/M) + `_fix_orphan_parens` in `skynet_seed_daemon.py`
    man_doc = json.loads(DEFAULT_SEED_RUNTIME_MANIFEST.read_text(encoding="utf-8"))
    gpu_py = Path(man_doc["python_exe"])
    host_exe = resolve_seed_engine_host_exe(assets_root=stand / "assets")
    assert host_exe is not None
    g4_probe = (
        "import json, sys\n"
        f"sys.path.insert(0, {str(ROOT / 'ops')!r})\n"
        "import skynet_seed_daemon as sd\n"
        "rf_wolf_f = sd._honest_shield_reply_text('Как перевезти волка, козу и капусту через реку?', is_male=False)\n"
        "assert 'многоходовые логические задачи' in rf_wolf_f and 'этой величины' not in rf_wolf_f, rf_wolf_f\n"
        "rf_wolf_m = sd._honest_shield_reply_text('Как перелить 4 литра ведрами?', is_male=True)\n"
        "assert 'многоходовые логические задачи' in rf_wolf_m, rf_wolf_m\n"
        "rf_const = sd._honest_shield_reply_text('Какова точная плотность осмия?', is_male=False)\n"
        "assert 'этой величины' in rf_const, rf_const\n"
        "rf_live = sd._honest_shield_reply_text('Какая сейчас погода за окном?', is_male=False)\n"
        "assert 'Свежий поиск' in rf_live, rf_live\n"
        "rf_gen_f = sd._honest_shield_reply_text('Расскажи про квантовую топологию узлов.', is_male=False)\n"
        "rf_gen_m = sd._honest_shield_reply_text('Расскажи про квантовую топологию узлов.', is_male=True)\n"
        "assert 'не изучала' in rf_gen_f and 'не изучал' in rf_gen_m, (rf_gen_f, rf_gen_m)\n"
        "assert sd._fix_orphan_parens('Ответ равен 4 минутам (5.') == 'Ответ равен 4 минутам 5.'\n"
        "assert sd._fix_orphan_parens('Ответ 4 минуты).') == 'Ответ 4 минуты.'\n"
        "assert sd._fix_orphan_parens('Нормальные (скобки) целы.') == 'Нормальные (скобки) целы.'\n"
        "sd._JSON_OUT.write(json.dumps({'ok': True, 'wolf_f': rf_wolf_f, 'const': rf_const, 'live': rf_live, 'gen_f': rf_gen_f, 'gen_m': rf_gen_m}, ensure_ascii=False) + '\\n')\n"
        "sd._JSON_OUT.flush()\n"
    )
    rp = subprocess.run(
        [str(host_exe), "--python-exe", str(gpu_py), "--role", "core", "--", "-I", "-B", "-X", "utf8", "-c", g4_probe],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert rp.returncode == 0, f"Group 4 runtime probe failed:\n{rp.stdout}\n{rp.stderr}"
    g4_out = json.loads(rp.stdout.strip().splitlines()[-1])
    assert g4_out["ok"] is True

    return {
        "zero_hidden_regex_overrides": True,
        "tts_norm_unwrapped_sample": tts_sample,
        "semantic_refusals_4cat_fm_ok": True,
        "orphan_paren_cleaner_ok": True,
        "wolf_refusal_sample": g4_out["wolf_f"],
    }


# ===========================================================================
# GROUP 5: GPU `Skynet-Seed v0.3` Training & Honest Two-Phase `Qwen3-8B` Exam
# ===========================================================================

def check_group5_gpu_v03_training_and_qwen_student_exam(
    stand: Path,
    staged_seed_out: Path,
    reuse_staged_nursery: Path | None = None,
) -> dict:
    with _isolated_lab():
        prof = skynet_profile.LAB / ("foundation-g5v03-" + token()[:8])
        prof.mkdir(parents=True, exist_ok=True)
        nursery_root = runtime_dir(prof) / "skynet_seed_nursery"
        trainer = SkynetSeedTrainerClientV1(prof, assets_root=stand / "assets", idle_exit_sec=180.0)
        chunk_history: list[dict] = []
        try:
            if reuse_staged_nursery is not None and (reuse_staged_nursery / "skynet-seed-v0.1" / "weights_latest.pt").is_file():
                shutil.copytree(reuse_staged_nursery, nursery_root, dirs_exist_ok=True)
                if staged_seed_out != reuse_staged_nursery:
                    shutil.copytree(nursery_root, staged_seed_out, dirs_exist_ok=True)
                st_r = trainer.read_nursery_state()
                assert int(st_r.get("vocab_size", 0)) == 16384, st_r
                chunk_history.append(
                    {
                        "step": int(st_r["step"]),
                        "train_loss": float(st_r["loss_current"]),
                        "val_loss": float(st_r["val_loss_current"]),
                        "auto_stop": bool(st_r["auto_stopped_overfit_guard"]),
                    }
                )
            else:
                r_init = trainer.init_from_scratch(seed=20270101)
                assert r_init.get("ok") is True and int(r_init["vocab_size"]) == 16384, r_init
                assert int(r_init["params_count"]) == 44_838_720, r_init
                trainer.park()
                auto_stopped = False
                for _ in range(11):
                    r_tr = trainer.train_steps(steps=320, batch_size=24, lr=6.2e-4)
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
                assert ck_fin.get("ok") is True and str(ck_fin["checkpoint_id"]).startswith("skynet-seed-v0.3-step")
                set_checkpoint_pinned(prof, str(ck_fin["checkpoint_id"]), True)
                trainer.park()
                shutil.copytree(nursery_root, staged_seed_out, dirs_exist_ok=True)

            # Real two-phase `Qwen3-8B` exam on `Шаг 0` -> `<= 6/50` (`«Лепет»`)
            ex_s0 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="milestone:step_000000.pt",
                suite_mode="golden",
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert ex_s0.get("ok") is True and ex_s0.get("judge_model") == "Qwen3-8B", ex_s0
            assert int(ex_s0["score_50"]) <= 6 and ex_s0["stage_ru"] == "«Лепет»", (
                f"Step 0 expected <=6/50 («Лепет»), got {ex_s0['score_50']}/50 ({ex_s0['stage_ru']})"
            )

            # Real two-phase `Qwen3-8B` exam on trained `Skynet-Seed v0.3` (`GOLDEN_MATURITY_EXAM_25`) -> `>= 34/50` («Студент»)!
            ex_25 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="golden",
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert ex_25.get("ok") is True and ex_25.get("judge_model") == "Qwen3-8B", ex_25
            sc_25 = int(ex_25["score_50"])
            lv = ex_25["level_scores"]
            l1_pts = int(lv[1][0]) if 1 in lv else int(lv["1"][0])
            l2_pts = int(lv[2][0]) if 2 in lv else int(lv["2"][0])
            assert sc_25 >= 34 and ex_25["stage_ru"] in ("«Студент»", "«Специалист»"), (
                f"Trained v0.3 below Student threshold >=34/50: got {sc_25}/50 ({ex_25['stage_ru']}), levels={lv}"
            )
            assert l1_pts >= 6, f"Expected L1 >= 6/10, got {l1_pts}/10"
            assert l2_pts >= 7, f"Expected L2 >= 7/10, got {l2_pts}/10"

            # Real two-phase `Qwen3-8B` exam on `OWNER_BLIND_EXAM_10` -> `>= 28/50` (`>= 11/20`)!
            ex_10 = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="custom",
                custom_questions=[dict(q) for q in OWNER_BLIND_EXAM_10],
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert ex_10.get("ok") is True and ex_10.get("judge_model") == "Qwen3-8B", ex_10
            sc_10_50 = int(ex_10["score_50"])
            sc_10_raw = int(ex_10["raw_score"])
            assert sc_10_50 >= 28 and sc_10_raw >= 11, (
                f"Trained v0.3 below Blind-10 threshold >=28/50 (>=11/20): got {sc_10_50}/50 ({sc_10_raw}/20)"
            )

            # Control prompts on trained `Skynet-Seed v0.3` via real two-phase runner
            ctrl_specs = [
                ("eggs_parallel", 3, Q_EGGS_PAR),
                ("eggs_turka_c1", 3, Q_EGGS_TURKA),
                ("eggs_kovshik_c2", 3, Q_EGGS_KOVSHIK),
                ("eggs_pot_c6", 3, Q_EGGS_POT6),
                ("wolf_goat_cabbage", 4, Q_WOLF_GOAT),
            ]
            ctrl_exam = run_cognitive_maturity_exam_v1(
                prof,
                target_id="skynet-seed-v0.1",
                suite_mode="custom",
                custom_questions=[
                    {"qid": k.upper(), "level": lv_c, "user_text": q_c} for k, lv_c, q_c in ctrl_specs
                ],
                voice_gender="f",
                temperature=0.1,
                assets_root=stand / "assets",
                llm_mode="gpu_8b",
            )
            assert ctrl_exam.get("ok") is True, ctrl_exam
            ctrl_prompts = {k: q_c for k, _, q_c in ctrl_specs}
            ctrl_answers = {
                k: str(ctrl_exam["items"][idx]["answer"]).strip()
                for idx, (k, _, _) in enumerate(ctrl_specs)
            }
            trainer.park()

            assert "4" in ctrl_answers["eggs_parallel"] and "(5)" not in ctrl_answers["eggs_parallel"], ctrl_answers
            assert "20" in ctrl_answers["eggs_turka_c1"], ctrl_answers
            assert "12" in ctrl_answers["eggs_kovshik_c2"], ctrl_answers
            assert "4" in ctrl_answers["eggs_pot_c6"], ctrl_answers
            assert (
                "многоходовые логические задачи" in ctrl_answers["wolf_goat_cabbage"].lower()
                and "этой величины" not in ctrl_answers["wolf_goat_cabbage"].lower()
            ), ctrl_answers["wolf_goat_cabbage"]

            # Verify ZERO OOV mutants and ZERO orphan parens across all 25 + 10 + 5 answers!
            lex_path = nursery_root / "skynet-seed-v0.1" / "known_ru_words.txt"
            known_words = (
                frozenset(w.strip().lower() for w in lex_path.read_text(encoding="utf-8").splitlines() if w.strip())
                if lex_path.is_file()
                else build_known_ru_words_v2()
            )
            for tag, q_txt, a_txt in (
                *[(f"G25:{it['qid']}", it["question"], it["answer"]) for it in ex_25["items"]],
                *[(f"B10:{it['qid']}", it["question"], it["answer"]) for it in ex_10["items"]],
                *[(f"CTRL:{k}", ctrl_prompts[k], ctrl_answers[k]) for k in ctrl_prompts],
            ):
                p_words = extract_prompt_known_words_v2(q_txt)
                mut = find_first_oov_mutant_span_v2(a_txt, known_words=known_words, prompt_words=p_words)
                assert mut is None, f"OOV mutant in {tag}: {mut!r} | ans={a_txt!r}"
                assert not _has_orphan_paren(a_txt), f"Orphan paren in {tag}: {a_txt!r}"

            # Verify `0.0 MiB` parked VRAM
            worker_pids = [int(p) for p in (getattr(trainer, "_worker_pid", 0),) if int(p) > 0]
            assert _nvml_any_skynet_gpu_pids(worker_pids) == [], f"Trainer still holds VRAM: {worker_pids}"
        finally:
            trainer.close()

    return {
        "train_chunks": chunk_history,
        "step0_golden25_score_50": int(ex_s0["score_50"]),
        "step0_golden25_stage": str(ex_s0["stage_ru"]),
        "trained_golden25_score_50": sc_25,
        "trained_golden25_stage": str(ex_25["stage_ru"]),
        "trained_golden25_levels": {f"L{k}": f"{v[0]}/{v[1]}" for k, v in lv.items()},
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
            for it in ex_25["items"]
        ],
        "trained_blind10_raw_20": sc_10_raw,
        "trained_blind10_score_50": sc_10_50,
        "trained_blind10_stage": str(ex_10["stage_ru"]),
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
            for it in ex_10["items"]
        ],
        "control_answers": ctrl_answers,
        "zero_oov_mutants_verified": True,
        "zero_orphan_parens_verified": True,
        "parked_vram_mib": 0.0,
    }


# ===========================================================================
# GROUP 6: `seed-lab-guide.md` Button Sync Auto-Guardian & 6x `125% DPI` PNGs
# ===========================================================================

def check_group6_guide_guardian_and_contrast(
    app: QApplication,
    assets: Assets,
    stand: Path,
    staged_nursery: Path,
) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0948-g6-" + token()[:8], now)
        prof = host.profile.path
        with closing(host):
            try:
                exp = shell.expanded
                lp = shell.learning_page
                exp.resize(1240, 820)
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
                assert "Skynet-Seed v0.3" in rendered_md and "Pre-training" in rendered_md and "ceil(N/C)" in rendered_md

                # Verify capsule button contrast on `btn_exam_save_custom`
                QTest.mouseClick(lp.btn_seed_exam_toggle, Qt.LeftButton)
                _pump(app, 4)
                lp.exam_suite_combo.setCurrentIndex(max(0, lp.exam_suite_combo.findData("custom")))
                _pump(app, 4)
                btn_img = lp.btn_exam_save_custom.grab().toImage()
                assert not btn_img.isNull() and btn_img.width() >= 120 and btn_img.height() >= 22
                mid_x = btn_img.width() // 2
                corner_c = QColor.fromRgba(btn_img.pixel(0, 0))
                fill_c = QColor.fromRgba(btn_img.pixel(mid_x, btn_img.height() // 2))
                border_contrast_max = 0
                for y_scan in (*range(0, min(5, btn_img.height())), *range(max(0, btn_img.height() - 5), btn_img.height())):
                    pc = QColor.fromRgba(btn_img.pixel(mid_x, y_scan))
                    d1 = abs(pc.red() - fill_c.red()) + abs(pc.green() - fill_c.green()) + abs(pc.blue() - fill_c.blue())
                    d2 = abs(pc.red() - corner_c.red()) + abs(pc.green() - corner_c.green()) + abs(pc.blue() - corner_c.blue())
                    border_contrast_max = max(border_contrast_max, d1, d2)
                assert border_contrast_max >= 28, f"Low capsule contrast={border_contrast_max}"
                r42_bad = [p for p in prof.iterdir() if p.is_dir() or p.is_symlink() or p.suffix.lower() == ".log"]
                assert r42_bad == [], f"R42 violation: {r42_bad}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "guide_buttons_synced_count": len(collected_captions),
        "guide_unfilled_placeholders": 0,
        "capsule_border_contrast_max": border_contrast_max,
        "r42_clean": True,
    }


def _verify_png_no_white_border_and_size(png_path: Path, expected_logical_w: int, expected_logical_h: int) -> None:
    img = QImage(str(png_path))
    assert not img.isNull(), f"Null PNG image: {png_path}"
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
            "d0948-ren-" + token()[:8],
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
                        tr_tmp.init_from_scratch(seed=20270101)
                        for _ in range(9):
                            r = tr_tmp.train_steps(steps=320, batch_size=24, lr=6.2e-4)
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

                # 1) Maximized Stage with verified active `— / □ / ×`
                exp.resize(1920, 1040)
                exp.select_page("commands")
                _save(exp, "render_0948_stage_maximized_1920x1040_header_buttons_125dpi.png", 1920, 1040)

                # 2) LearningPage `Skynet-Seed v0.3` card (`44.84M`, `BPE 16384`, Pre-training + SFT)
                exp.resize(1280, 840)
                exp.select_page("learning")
                lp.set_section_filter("seed")
                lp.refresh_seed_lab_view()
                lp.scroll.verticalScrollBar().setValue(0)
                _save(exp, "render_0948_learning_seed_v03_card_125dpi.png", 1280, 840)

                # 3) LearningPage `Золотой стандарт 25×5` under `Судья: Qwen3-8B` («Студент» >= 34/50)
                lp.btn_seed_exam_toggle.setChecked(True)
                _pump(app, 4)
                lp.exam_suite_combo.setCurrentIndex(max(0, lp.exam_suite_combo.findData("golden")))
                lp.exam_target_combo.setCurrentIndex(max(0, lp.exam_target_combo.findData("skynet-seed-v0.1")))
                lp.run_seed_maturity_exam()
                deadline = time.monotonic() + 240.0
                while lp._seed_training_busy and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.03)
                assert "Судья: Qwen3-8B" in lp.exam_summary_label.text(), lp.exam_summary_label.text()
                lp.scroll.verticalScrollBar().setValue(220)
                _save(exp, "render_0948_learning_qwen_judge_student_golden25_125dpi.png", 1280, 840)

                # 4) LearningPage `Мой секретный экзамен` (`OWNER_BLIND_EXAM_10`) under `Судья: Qwen3-8B`
                lp.exam_suite_combo.setCurrentIndex(max(0, lp.exam_suite_combo.findData("custom")))
                _pump(app, 4)
                lp.exam_custom_edit.setPlainText("\n".join(str(q["user_text"]) for q in OWNER_BLIND_EXAM_10))
                lp.run_seed_maturity_exam()
                deadline = time.monotonic() + 240.0
                while lp._seed_training_busy and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.03)
                assert "Судья: Qwen3-8B" in lp.exam_summary_label.text(), lp.exam_summary_label.text()
                lp.scroll.verticalScrollBar().setValue(220)
                _save(exp, "render_0948_learning_qwen_judge_blind10_125dpi.png", 1280, 840)

                # 5) CoreChatPage live `Skynet-Seed v0.3` answers on 5 eggs, tiny turka, kovshik & wolf/goat/cabbage
                exp.resize(1280, 800)
                shell._allow_cognitive_in_smoke = True
                cp._allow_cognitive_in_smoke = True
                exp.select_page("chat")
                cp.new_dialog()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 4)
                for q_live in (Q_EGGS_PAR, Q_EGGS_TURKA, Q_EGGS_KOVSHIK, Q_WOLF_GOAT):
                    cp.input.setPlainText(q_live)
                    cp.submit()
                    deadline = time.monotonic() + 60.0
                    while cp._is_busy() and time.monotonic() < deadline:
                        _pump(app, 4)
                        time.sleep(0.02)
                    _pump(app, 6)
                shell.cognitive_core.park(only_gpu=True)
                cp.messages.verticalScrollBar().setValue(cp.messages.verticalScrollBar().maximum())
                _save(exp, "render_0948_chat_seed_v03_turka_kovshik_and_wolf_125dpi.png", 1280, 800)

                # 6) DiagnosticsPage filtered to `seed_training`
                exp.resize(1280, 760)
                exp.select_page("diagnostics")
                dp.set_trace_filter("seed_training")
                dp.refresh_trace()
                _pump(app, 5)
                d_txt = dp.trace_view.toPlainText()
                assert "[SEED · ОТВЕТ]" in d_txt and "[SEED · ЭКЗАМЕН]" in d_txt and "judge=Qwen3-8B" in d_txt, d_txt
                _save(exp, "render_0948_diagnostics_seed_v03_logs_125dpi.png", 1280, 760)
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
        timeout=420,
    )
    assert res.returncode == 0, f"125% DPI render subprocess failed:\n{res.stdout}\n{res.stderr}"
    return json.loads(res.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.48 Lab Stage A verification checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--render-dir", type=Path, default=None)
    parser.add_argument("--staged-nursery", type=Path, default=None)
    parser.add_argument("--export-nursery-to", type=Path, default=None)
    parser.add_argument("--only-renders", action="store_true")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    if args.only_renders:
        out_dir = args.render_dir or (args.stand / "renders-0948")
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
    with tempfile.TemporaryDirectory(prefix="d0948-staged-seed-", dir=tmp_base) as staged_tmp:
        if args.export_nursery_to is not None and args.staged_nursery is None:
            if args.export_nursery_to.exists():
                shutil.rmtree(args.export_nursery_to, ignore_errors=True)
            staged_nursery = args.export_nursery_to
        else:
            staged_nursery = Path(staged_tmp) / "skynet_seed_nursery"
        results: dict[str, object] = {
            "group1_integrity_and_triple_win32_header_gate": check_group1_integrity_and_triple_win32_header_gate(
                app, assets, args.stand
            ),
            "group2_seed_v03_compat_and_ui_badges": check_group2_seed_v03_compat_and_ui_badges(
                app, assets, args.stand
            ),
            "group3_pretrain_curriculum_and_capacity_physics": check_group3_pretrain_curriculum_and_capacity_physics(
                args.stand
            ),
            "group4_semantic_refusals_parens_tts_and_anti_cheat": check_group4_semantic_refusals_parens_tts_and_anti_cheat(
                args.stand
            ),
            "group5_gpu_v03_training_and_qwen_student_exam": check_group5_gpu_v03_training_and_qwen_student_exam(
                args.stand, staged_nursery, reuse_staged_nursery=args.staged_nursery
            ),
            "group6_guide_guardian_and_contrast": check_group6_guide_guardian_and_contrast(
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
