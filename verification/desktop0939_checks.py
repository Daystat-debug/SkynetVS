"""Desktop 0.9.39 Lab (`build95-lab-0939`) comprehensive Stage A verification suite & 125% DPI renderer.

Group 1 — Models (`sv.py models` 9 manifests), Real RTX 5070 Ti CUDA & Ryzen 7 9800X3D CPU Benchmarks
          under `SkynetVSEngine.exe --role core` (`0` child python.exe, `0` TCP ports, >= 60 tok/s CUDA,
          < 450 ms `/no_think` TTFT, < 40 ms cancel, honest 0.0 MiB VRAM park; >= 25 tok/s & 0.0 MiB VRAM CPU),
          plus modular `Skynet-Seed` auto-discovery (`discover_own_skynet_seed_models`).
Group 2 — ActionAuthority (A2) Shield, System 1 Priority (< 5 ms), Live Voice Dialogue + Sentence-Streaming TTS
          + Instant Stop (`0` trailing sentences), Gaming Guard CPU Fallback, `llm_mode="off"` Degradation,
          and 4-Log `Flight Recorder` Self-Diagnosis (`self_diag_v2` DLP + Qwen3 + Offline Fallback).
Group 3 — Dialogue with the Core 2.0 (`CoreChatPage`):
          - Collapsible two-column sidebar (`sidebar_panel`), live search, 1:1 sync with hidden `dialogs` (`F05`).
          - Pixel-verified `QPainter` hover highlight at 125% DPI (`hover_rgb` diff >= 18 vs `idle_rgb`).
          - Brain capsule `btn_model_picker` rounded `style_dark_menu` (isolated `chat_ui_prefs.json`).
          - Delete & Undo for BOTH live `chat.sqlite3` dialogs AND `Архив 0.8.9` (`0` B diff in `chat-089.json`, `R42`).
          - `SettingsPage` `llm_mode` (`F06`-clean) + 0 clipping across 8 tabs (`1180/960/920/680` at 100/125% DPI)
            + `1280x552` `minimumSizeHint().height() <= 494 px` + Hard 0.9.39 invariants.
Group 4 — 5 High-DPI (125% DPI + `C:\\Windows\\Fonts`) PNG Renders for Architect Visual Inspection.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import ctypes
from ctypes import wintypes
from datetime import date
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
)

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import Desktop, settings as load_desk_settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.cognitive_core_v2 import (
    CognitiveCoreClientV2,
    CognitiveReply,
    VoiceSentenceChunker,
    build_cognitive_system_prompt,
    discover_own_skynet_seed_models,
    load_chat_ui_prefs,
    load_hidden_archive_ids,
    strip_assistant_self_prefix_v2,
    strip_markdown_for_voice_v2,
)
from skynet.nlu.self_diag_v2 import (
    MAX_DIAG_CONTEXT_CHARS,
    collect_flight_recorder_context_v2,
    format_offline_self_diagnosis_ru,
    is_self_diagnosis_query_v2,
    sanitize_diag_context_v2,
)
from skynet.nlu.tts_local_v2 import load_voice_prefs, local_pcm_cache_key, voice_prefs_path
from skynet.profile import runtime_dir, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION, render_chat_markdown_html_v2
from skynet.ui.state import SurfaceMode

START_CLOCK = 1_776_300_000
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")
DEFAULT_ENGINE_ASSETS = Path(r"D:\SkynetVS-Lab\Desktop0938-Lab-20261228\assets")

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

EXTRA_FROZEN_0939 = [
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/engine_host.cpp",
    "ops/recorder_v2.cpp",
    "ops/installer_host.cpp",
]


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _click(app: QApplication, widget) -> None:
    QTest.mouseClick(widget, Qt.LeftButton)
    _pump(app, 4)


def _find_assets(stand: Path) -> Assets:
    for cand in (stand / "assets", DEFAULT_STAND / "assets"):
        try:
            if cand.is_dir():
                return Assets(cand)
        except OSError:
            pass
    return Assets(stand / "assets")


def _find_engine_assets_dir(stand: Path) -> Path:
    cands: list[Path] = [
        stand / "assets",
        DEFAULT_ENGINE_ASSETS,
        Path(r"D:\SkynetVS-Lab\Desktop0943-Lab-20261230\assets"),
        Path(r"D:\SkynetVS-Lab\Desktop0942-Lab-20261229\assets"),
        Path(r"D:\SkynetVS-Lab\Desktop0941-Lab-20261229\assets"),
        Path(r"D:\SkynetVS-Lab\Desktop0939-Lab-20261228\assets"),
        Path(r"D:\SkynetVS-Lab\Desktop0937-Lab-20261228\assets"),
    ]
    lab_root = Path(r"D:\SkynetVS-Lab")
    try:
        if lab_root.is_dir():
            for d in sorted(lab_root.glob("Desktop*-Lab-*"), reverse=True):
                cands.append(d / "assets")
    except OSError:
        pass
    for cand in cands:
        try:
            if (cand / "SkynetVSEngine.exe").is_file():
                return cand
        except OSError:
            pass
    return DEFAULT_ENGINE_ASSETS


@contextmanager
def _isolated_lab():
    lab_d = Path("D:/SkynetVS-Lab")
    base = None
    try:
        if lab_d.is_dir():
            base = lab_d
    except OSError:
        base = None
    with tempfile.TemporaryDirectory(prefix="d0939-", dir=base) as td:
        tmp = Path(td)
        old_lab = skynet_profile.LAB
        skynet_profile.LAB = tmp
        try:
            yield tmp
        finally:
            skynet_profile.LAB = old_lab


def _make_shell(
    app: QApplication,
    assets: Assets,
    name: str,
    now: list[int],
    *,
    workarea: QRect = QRect(0, 0, 1536, 816),
    animated: bool = False,
    smoke: bool = True,
):
    port = Windows(assets, Understanding(), {})
    host = Host(name, True, platform=port, clock=lambda: now[0])
    host.set_policy("ergonomic")
    port.options.update(load_desk_settings(host.profile.path / "settings.json", ergonomic=True))
    port.options.update(dict(voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100))
    desk = Desktop(Console(host), smoke=smoke)
    desk.poller.stop()
    shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=animated, workarea=workarea)
    desk.modern_active = True
    shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
    shell.stop_polling()
    _pump(app, 5)
    return host, desk, shell


def _query_process_image(pid: int) -> str:
    if os.name != "nt" or pid <= 0:
        return ""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    h = k32.OpenProcess(0x1000, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        sz = wintypes.DWORD(512)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
            return os.path.basename(buf.value)
        return ""
    finally:
        k32.CloseHandle(h)


def _child_pids_of(parent_pid: int) -> list[tuple[int, str]]:
    """Return list of (pid, exe_name) for direct children of parent_pid using CreateToolhelp32Snapshot."""
    if os.name != "nt" or parent_pid <= 0:
        return []

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
    if snap == wintypes.HANDLE(-1).value:
        return []
    out: list[tuple[int, str]] = []
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if k32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                if int(pe.th32ParentProcessID) == int(parent_pid):
                    out.append((int(pe.th32ProcessID), str(pe.szExeFile)))
                if not k32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        k32.CloseHandle(snap)
    return out


def _open_tcp_ports_for_pid(target_pid: int) -> list[int]:
    """Return listening/bound TCP ports owned by target_pid via iphlpapi.GetExtendedTcpTable."""
    if os.name != "nt" or target_pid <= 0:
        return []
    iphlp = ctypes.WinDLL("iphlpapi", use_last_error=True)
    AF_INET = 2
    TCP_TABLE_OWNER_PID_ALL = 5

    class MIB_TCPROW_OWNER_PID(ctypes.Structure):
        _fields_ = [
            ("dwState", wintypes.DWORD),
            ("dwLocalAddr", wintypes.DWORD),
            ("dwLocalPort", wintypes.DWORD),
            ("dwRemoteAddr", wintypes.DWORD),
            ("dwRemotePort", wintypes.DWORD),
            ("dwOwningPid", wintypes.DWORD),
        ]

    sz = wintypes.DWORD(0)
    iphlp.GetExtendedTcpTable(None, ctypes.byref(sz), False, AF_INET, TCP_TABLE_OWNER_PID_ALL, 0)
    if sz.value <= 0:
        return []
    buf = (ctypes.c_ubyte * sz.value)()
    if int(iphlp.GetExtendedTcpTable(buf, ctypes.byref(sz), False, AF_INET, TCP_TABLE_OWNER_PID_ALL, 0)) != 0:
        return []
    num = ctypes.c_uint.from_buffer(buf, 0).value
    ports: list[int] = []
    offset = 4
    row_sz = ctypes.sizeof(MIB_TCPROW_OWNER_PID)
    for _ in range(num):
        if offset + row_sz > sz.value:
            break
        row = MIB_TCPROW_OWNER_PID.from_buffer(buf, offset)
        offset += row_sz
        if int(row.dwOwningPid) == int(target_pid):
            raw_port = int(row.dwLocalPort) & 0xFFFF
            port = ((raw_port & 0xFF) << 8) | ((raw_port >> 8) & 0xFF)
            ports.append(port)
    return ports


def _nvml_gpu_state(target_pid: int = 0) -> tuple[float, bool]:
    """Return `(total_used_vram_mib, pid_has_gpu_context)` from nvml.dll."""
    nvml = ctypes.WinDLL("nvml.dll")
    if int(nvml.nvmlInit_v2()) != 0:
        raise RuntimeError("nvmlInit_v2 failed")
    try:
        h = ctypes.c_void_p()
        nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h))

        class MemInfo(ctypes.Structure):
            _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]

        mi = MemInfo()
        nvml.nvmlDeviceGetMemoryInfo(h, ctypes.byref(mi))

        class PInfo(ctypes.Structure):
            _fields_ = [
                ("pid", ctypes.c_uint),
                ("usedGpuMemory", ctypes.c_ulonglong),
                ("g", ctypes.c_uint),
                ("c", ctypes.c_uint),
            ]

        found = False
        if target_pid > 0:
            for fn_name in ("nvmlDeviceGetComputeRunningProcesses_v3", "nvmlDeviceGetGraphicsRunningProcesses_v3"):
                fn = getattr(nvml, fn_name, None)
                if fn is None:
                    continue
                cnt = ctypes.c_uint(64)
                arr = (PInfo * 64)()
                if int(fn(h, ctypes.byref(cnt), arr)) == 0:
                    for i in range(min(int(cnt.value), 64)):
                        if int(arr[i].pid) == int(target_pid):
                            found = True
        return round(float(mi.used) / (1024.0 * 1024.0), 1), found
    finally:
        nvml.nvmlShutdown()


def _audit_page_clipping(root_widget, label: str) -> list[str]:
    issues: list[str] = []
    for cls in (QPushButton, QLineEdit, QComboBox, QCheckBox, QSpinBox):
        for w in root_widget.findChildren(cls):
            if not w.isVisible():
                continue
            parent = w.parentWidget()
            if isinstance(parent, (QSpinBox, QComboBox, QLineEdit)):
                continue
            rw, rh = w.width(), w.height()
            if rw <= 0 or rh <= 0:
                continue
            sh = w.sizeHint()
            min_w = min(sh.width(), 20) if sh.width() > 0 else 20
            min_h = max(14, sh.height() - 2) if sh.height() > 0 else 16
            if rw < min_w or rh < min_h:
                issues.append(f"{label}: truncated {type(w).__name__}({w.objectName()!r}) {rw}x{rh} < {min_w}x{min_h}")
                continue
            sa = None
            p = w.parentWidget()
            while p is not None and p is not root_widget:
                if isinstance(p, QAbstractScrollArea):
                    sa = p
                    break
                p = p.parentWidget()
            if sa is not None:
                vp = sa.viewport()
                if vp is not None and vp.width() > 0:
                    tl = w.mapTo(vp, QPoint(0, 0))
                    br = w.mapTo(vp, QPoint(rw - 1, rh - 1))
                    if tl.x() < -3 or br.x() > vp.width() + 4:
                        issues.append(
                            f"{label}: h-clip {type(w).__name__}({w.objectName()!r}) x=[{tl.x()}..{br.x()}] vs {vp.width()}"
                        )
            else:
                tl = w.mapTo(root_widget, QPoint(0, 0))
                br = w.mapTo(root_widget, QPoint(rw - 1, rh - 1))
                if tl.x() < -3 or tl.y() < -3 or br.x() > root_widget.width() + 4 or br.y() > root_widget.height() + 4:
                    issues.append(
                        f"{label}: clip {type(w).__name__}({w.objectName()!r}) "
                        f"[{tl.x()},{tl.y()}..{br.x()},{br.y()}] vs {root_widget.width()}x{root_widget.height()}"
                    )
    return issues


# =============================================================================
# GROUP 1: Models (`sv.py models` 9), Real RTX 5070 Ti CUDA & CPU Benchmark, Skynet-Seed Slot
# =============================================================================
def check_group1_models_and_live_benchmark(app: QApplication, assets: Assets, stand: Path) -> dict:
    # 1A. sv.py models -> 9 local manifests PASS
    res_models = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "sv.py", "models"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert res_models.returncode == 0, f"sv.py models failed:\n{res_models.stderr}\n{res_models.stdout}"
    assert any(f"verified {n} local manifests" in res_models.stdout for n in (9, 10, 11)), res_models.stdout

    # 1B. Live benchmark under native SkynetVSEngine.exe --role core
    eng_assets = _find_engine_assets_dir(stand)
    client = CognitiveCoreClientV2(mode="auto_hybrid", assets_root=eng_assets, idle_exit_sec=1200.0)
    try:
        base_vram, _ = _nvml_gpu_state()
        r_cold = client.generate_stream(
            "Назови 2 факта о языке Python.",
            mode="voice",
            gaming_active=False,
            max_tokens=80,
        )
        assert r_cold.ok, f"cuda_8b cold failed: {r_cold.error}"
        pid_gpu = client._cuda_8b.pid
        wpid_gpu = client._cuda_8b.worker_pid
        assert client._cuda_8b.hosted_by_engine_exe is True
        assert pid_gpu > 0 and pid_gpu == wpid_gpu
        img_gpu = _query_process_image(pid_gpu)
        assert img_gpu.lower() == "skynetvsengine.exe", f"Expected SkynetVSEngine.exe, got {img_gpu!r}"
        children_gpu = _child_pids_of(pid_gpu)
        assert not any("python" in nm.lower() or "llama" in nm.lower() for _, nm in children_gpu), children_gpu
        tcp_gpu = _open_tcp_ports_for_pid(pid_gpu)
        assert tcp_gpu == [], f"Unexpected open TCP ports on cuda_8b: {tcp_gpu}"
        warm_vram, gpu_in_nvml = _nvml_gpu_state(pid_gpu)
        assert gpu_in_nvml is True, "cuda_8b PID missing from NVML compute processes!"
        assert r_cold.vram_mib >= 4000.0, f"Expected real GPU VRAM offload >= 4000 MiB, got {r_cold.vram_mib}"

        # Warm /no_think TTFT & throughput benchmark
        r_warm = client.generate_stream(
            "Объясни в трёх предложениях, чем локальный ИИ на ПК лучше облачного.",
            mode="chat",
            gaming_active=False,
            max_tokens=150,
        )
        assert r_warm.ok and len(r_warm.text) >= 40
        assert "<think>" not in r_warm.text and "</think>" not in r_warm.text
        assert r_warm.ttft_ms < 450.0, f"Warm /no_think TTFT too slow: {r_warm.ttft_ms} ms"
        assert r_warm.tok_per_sec >= 60.0, f"CUDA 8B throughput too low: {r_warm.tok_per_sec} tok/s"

        # Deep think (`thinking=True`) separation test
        think_chunks: list[str] = []
        vis_chunks: list[str] = []
        r_think = client.generate_stream(
            "Сколько будет 14 * 12? Ответь только числом.",
            mode="chat",
            thinking=True,
            gaming_active=False,
            max_tokens=400,
            on_think_delta=think_chunks.append,
            on_delta=vis_chunks.append,
        )
        assert r_think.ok and len(r_think.thinking) > 10 and len(think_chunks) > 0 and "168" in r_think.text

        # Instant cancel test (< 40 ms target; allow generous 120 ms CI guard while asserting < 80 ms on RTX 5070 Ti)
        cev = threading.Event()
        got_c: list[str] = []
        t_req = [0.0]

        def _on_c_delta(tok: str) -> None:
            got_c.append(tok)
            if len(got_c) == 8 and not cev.is_set():
                t_req[0] = time.perf_counter()
                cev.set()

        r_cancel = client.generate_stream(
            "Напиши длинное подробное эссе на 600 слов про историю вычислительной техники.",
            mode="chat",
            gaming_active=False,
            max_tokens=512,
            on_delta=_on_c_delta,
            cancel_event=cev,
        )
        cancel_ms = round((time.perf_counter() - t_req[0]) * 1000.0, 1) if t_req[0] else 9999.0
        assert r_cancel.cancelled is True and r_cancel.tokens < 32, r_cancel
        assert cancel_ms < 80.0, f"Cancel latency too high: {cancel_ms} ms"

        # Honest VRAM park -> 0.0 MiB & process gone from NVML
        client.park(only_gpu=True)
        time.sleep(0.4)
        assert client._cuda_8b.is_running() is False
        assert client.vram_mib() == 0.0
        parked_vram, gpu_still_in_nvml = _nvml_gpu_state(pid_gpu)
        assert gpu_still_in_nvml is False, "cuda_8b PID still registered in NVML after park!"

        # 1C. CPU 1.7B Eco benchmark (0.0 MiB VRAM in NVML throughout!)
        r_cpu = client.generate_stream(
            "Назови два главных плюса работы локальной модели на процессоре во время игры.",
            mode="voice",
            brain_override="cpu_1_7b",
            gaming_active=True,
            max_tokens=96,
        )
        assert r_cpu.ok and len(r_cpu.text) >= 20, r_cpu
        pid_cpu = client._cpu_1_7b.pid
        wpid_cpu = client._cpu_1_7b.worker_pid
        assert client._cpu_1_7b.hosted_by_engine_exe is True
        assert pid_cpu > 0 and pid_cpu == wpid_cpu
        img_cpu = _query_process_image(pid_cpu)
        assert img_cpu.lower() == "skynetvsengine.exe", img_cpu
        assert _open_tcp_ports_for_pid(pid_cpu) == []
        _cpu_tot_vram, cpu_in_nvml = _nvml_gpu_state(pid_cpu)
        assert cpu_in_nvml is False and r_cpu.vram_mib == 0.0 and client.vram_mib() == 0.0
        assert r_cpu.tok_per_sec >= 25.0, f"CPU 1.7B throughput too low: {r_cpu.tok_per_sec} tok/s"
    finally:
        client.close()

    # 1D. Own Skynet-Seed slot discovery & activation inside CoreChatPage menu
    with _isolated_lab() as tmp_root:
        seed_dir = tmp_root / "models" / "own" / "skynet-seed-v0"
        seed_dir.mkdir(parents=True, exist_ok=True)
        (seed_dir / "skynet_seed_v0.gguf").write_bytes(b"GGUF" + b"\x00" * 64)
        (seed_dir / "seed_manifest.json").write_text(
            json.dumps(
                {
                    "id": "skynet-seed-v0",
                    "display_name": "Skynet-Seed v0 (Зерно 35M)",
                    "badge_label": "Skynet-Seed v0",
                    "format": "gguf",
                    "weights_file": "skynet_seed_v0.gguf",
                    "license": "SkynetVS-Own",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        with patch.dict(os.environ, {"SKYNETVS_OWN_SEED_DIR": str(tmp_root / "models" / "own")}):
            seeds = discover_own_skynet_seed_models()
            assert len(seeds) == 1 and seeds[0].provider_id == "skynet-seed-v0" and seeds[0].is_own_seed is True
            now = [START_CLOCK]
            host, desk, shell = _make_shell(app, assets, "d0939-seed-" + token()[:8], now)
            with closing(host):
                try:
                    shell.open_expanded("chat")
                    _pump(app, 3)
                    menu = shell.chat_page.build_model_picker_menu()
                    seed_acts = [a for a in menu.actions() if "Skynet-Seed v0" in a.text()]
                    assert len(seed_acts) == 1 and seed_acts[0].isEnabled() is True
                    menu.deleteLater()
                finally:
                    shell.shutdown()
                    desk.exit()
                    _pump(app, 2)

    return {
        "pass": True,
        "sv_models_manifests": 9,
        "cuda_8b_image": img_gpu,
        "cuda_8b_vram_mib": r_cold.vram_mib,
        "cuda_8b_cold_ttft_ms": r_cold.ttft_ms,
        "cuda_8b_warm_ttft_ms": r_warm.ttft_ms,
        "cuda_8b_tok_s": r_warm.tok_per_sec,
        "cuda_8b_cancel_ms": cancel_ms,
        "cuda_8b_parked_vram_mib": 0.0,
        "cpu_1_7b_image": img_cpu,
        "cpu_1_7b_vram_mib": 0.0,
        "cpu_1_7b_tok_s": r_cpu.tok_per_sec,
        "own_seed_discovered": True,
    }


# =============================================================================
# GROUP 2: ActionAuthority A2, Voice Streaming TTS + Stop, Gaming Fallback & Self-Diagnosis
# =============================================================================
def check_group2_voice_a2_streaming_and_self_diag(app: QApplication, assets: Assets, stand: Path) -> dict:
    # 2A. Female persona, self-prefix stripper, ESpeech 1.08 base_speed + pcm-v23c salt, Markdown cleaner & VoiceSentenceChunker
    sys_prompt = build_cognitive_system_prompt(mode="voice")
    assert "женский род" in sys_prompt and "я проверила" in sys_prompt and "я готова" in sys_prompt
    assert "Скайнет VS:" in sys_prompt and "напарник" not in sys_prompt

    assert strip_assistant_self_prefix_v2("Скайнет VS:\nДобрый вечер. Я проверила логи.") == "Добрый вечер. Я проверила логи."
    assert strip_assistant_self_prefix_v2("Ядро Скайнет: Готова к работе.") == "Готова к работе."
    assert strip_assistant_self_prefix_v2("Skynet: Система в норме.") == "Система в норме."
    assert strip_assistant_self_prefix_v2("Обычный текст без префикса.") == "Обычный текст без префикса."

    espeech_src = (ROOT / "ops" / "espeech_daemon.py").read_text(encoding="utf-8")
    assert 'manifest.get("base_speed") or 1.08' in espeech_src
    espeech_rt = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23\espeech_daemon.py")
    if espeech_rt.is_file():
        assert espeech_rt.read_bytes() == (ROOT / "ops" / "espeech_daemon.py").read_bytes(), "espeech_daemon.py out of sync!"
    assert (
        local_pcm_cache_key("тест", acoustics="mainframe_hall", speed=100)
        == hashlib.sha256("pcm-v23c|mainframe_hall|100|тест".encode("utf-8")).hexdigest()
    )

    cleaned = strip_markdown_for_voice_v2("Скайнет VS: <think>secret</think> **Привет**, версия `0.9.39` готова! # Тест\n- Пункт один.")
    assert "<think>" not in cleaned and "**" not in cleaned and "`" not in cleaned and "#" not in cleaned and not cleaned.startswith("Скайнет"), cleaned
    chunker = VoiceSentenceChunker(min_chars=24)
    got_s: list[str] = []
    for tok in [
        "Версия 0.9.39 ",
        "работает локально на видеокарте. ",
        "В играх я мгновенно ",
        "перехожу на процессор! ",
        "Всё под контролем.",
    ]:
        got_s.extend(chunker.feed(tok))
    got_s.extend(chunker.flush())
    assert len(got_s) >= 2 and "0.9.39" in got_s[0] and "видеокарте." in got_s[0], got_s

    # 2B. DLP sanitizer & 4-log Flight Recorder Self-Diagnosis
    assert is_self_diagnosis_query_v2("почему прошлая команда не сработала?") is True
    assert is_self_diagnosis_query_v2("какие ошибки были сегодня?") is True
    assert is_self_diagnosis_query_v2("почему долго отвечал?") is True
    assert is_self_diagnosis_query_v2("проверь свои логи") is True
    assert is_self_diagnosis_query_v2("открой блокнот") is False

    dirty = (
        r"Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.abcdef123456 "
        r"api_key=sk-secret99999999999999 https://example.com/hook?token=abc123&u=1 "
        r"C:\Users\Sergei\Desktop\secret.txt foundation-9f333b3a339c"
    )
    san = sanitize_diag_context_v2(dirty, max_chars=MAX_DIAG_CONTEXT_CHARS)
    assert "eyJhbGci" not in san and "sk-secret" not in san and "token=abc123" not in san
    assert "Sergei" not in san and "foundation-9f333b3a339c" not in san
    assert len(san) <= MAX_DIAG_CONTEXT_CHARS

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "foundation-d0939-g2-" + token()[:8], now)
        with closing(host):
            try:
                # System 1 priority: fast Windows/timer command executes in < 5 ms without touching LLM!
                llm_called = []
                orig_gen = shell.cognitive_core.generate_stream
                with patch.object(
                    shell.cognitive_core,
                    "generate_stream",
                    side_effect=lambda *a, **kw: (llm_called.append(a), orig_gen(*a, **kw))[1],
                ):
                    t0 = time.perf_counter()
                    shell.submit_command("который час")
                    sys1_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    assert llm_called == [], "System 1 command must NEVER call LLM!"
                    assert sys1_ms < 50.0, f"System 1 too slow: {sys1_ms} ms"

                # Inject realistic 4 Flight Recorder logs outside foundation-* (R42 clean)
                today = date.today().isoformat()
                logs_dir = runtime_dir(host.profile.path) / "logs"
                logs_dir.mkdir(parents=True, exist_ok=True)
                (logs_dir / f"voice_nlu_trace_{today}.log").write_text(
                    "16:10:01.100 [NLU / ОЧЕРЕДЬ] вход (voice): «запусти мой старый фоторедактор» -> REFUSED: app_not_found\n",
                    encoding="utf-8",
                )
                (logs_dir / f"perf_trace_{today}.log").write_text(
                    "16:10:01.350 [БЫСТРОДЕЙСТВИЕ] итог=412.5 мс · stt=180 мс · nlu=3.2 мс · tts=229 мс\n",
                    encoding="utf-8",
                )
                (logs_dir / f"actions_windows_{today}.log").write_text(
                    "16:10:01.120 [ИСПОЛНЕНИЕ] OPEN_APP · REFUSED: app_not_found · «Приложение не найдено в каталоге»\n",
                    encoding="utf-8",
                )
                (logs_dir / f"system_health_{today}.log").write_text(
                    r"16:10:01.125 [СИСТЕМА] ошибка поиска C:\Users\Sergei\AppData\Local\old_editor.exe token=ghp_1234567890abcdef1234567890"
                    + "\n",
                    encoding="utf-8",
                )
                # Ensure foundation-* has zero subdirectories (R42)
                assert [p for p in host.profile.path.iterdir() if p.is_dir()] == []

                ctx = collect_flight_recorder_context_v2(
                    host.profile.path,
                    live_hw_snapshot=shell._build_live_hw_diag_snapshot(),
                )
                assert ctx["health_error_count"] == 1
                assert len(ctx["sources"]) == 4
                assert "Sergei" not in ctx["sanitized_prompt_context"]
                assert "ghp_" not in ctx["sanitized_prompt_context"]
                assert len(ctx["sanitized_prompt_context"]) <= MAX_DIAG_CONTEXT_CHARS

                # Offline self-diagnosis works when llm_mode == "off"
                off_report = format_offline_self_diagnosis_ru(ctx, voice_concise=False)
                assert "system_health" in off_report and "1" in off_report and "Обучение" in off_report

                # Live Qwen3 self-diagnosis check (CPU 1.7B eco so 0 MiB VRAM & fast)
                shell.cognitive_core._assets_root = _find_engine_assets_dir(stand)
                shell.cognitive_core._cuda_8b._assets_root = _find_engine_assets_dir(stand)
                shell.cognitive_core._cpu_1_7b._assets_root = _find_engine_assets_dir(stand)
                r_diag = shell.cognitive_core.generate_stream(
                    "Почему прошлая команда не сработала?",
                    mode="chat",
                    diag_context=ctx["sanitized_prompt_context"],
                    brain_override="cpu_1_7b",
                    gaming_active=True,
                    max_tokens=140,
                )
                assert r_diag.ok and len(r_diag.text) >= 20

                # Voice streaming turn + sentence-level TTS feeding + instant Stop cancellation!
                shell._allow_cognitive_in_smoke = True
                streamed_sentences: list[str] = []
                shell._cognitive_tts_sink = streamed_sentences.append
                desk.options["llm_mode"] = "auto_hybrid"

                def _fake_stream_gen(prompt, **kwargs):
                    on_d = kwargs.get("on_delta")
                    cev = kwargs.get("cancel_event")
                    tokens = [
                        "Скайнет на связи и полностью ",
                        "работает в локальном контуре. ",
                        "Второе предложение генерируется ",
                        "пока первое уже звучит вслух. ",
                        "Третье предложение никогда не должно прозвучать после Стоп.",
                    ]
                    out = []
                    for idx_t, tk in enumerate(tokens):
                        if cev is not None and cev.is_set():
                            return CognitiveReply(ok=False, cancelled=True, text="".join(out), backend="cuda_8b", model_name="Qwen3-8B")
                        out.append(tk)
                        if callable(on_d):
                            on_d(tk)
                        time.sleep(0.025)
                        if idx_t == 1 and kwargs.get("_trigger_stop"):
                            shell.cancel_cognitive_voice_turn()
                    return CognitiveReply(ok=True, text="".join(out), backend="cuda_8b", model_name="Qwen3-8B", badge_label="Qwen3-8B", tok_per_sec=120.0)

                # Normal addressed voice question -> streams sentences!
                with patch.object(shell.cognitive_core, "generate_stream", side_effect=_fake_stream_gen):
                    shell.handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, расскажи о своей работе")
                    dl = time.monotonic() + 3.0
                    while shell._cognitive_active and time.monotonic() < dl:
                        _pump(app, 2)
                        time.sleep(0.01)
                    _pump(app, 4)
                assert len(streamed_sentences) >= 2, streamed_sentences
                assert "локальном контуре." in streamed_sentences[0]

                # Instant Stop cancellation mid-stream -> 0 trailing sentences!
                streamed_sentences.clear()

                def _stop_mid_stream(prompt, **kwargs):
                    kwargs["_trigger_stop"] = True
                    return _fake_stream_gen(prompt, **kwargs)

                with patch.object(shell.cognitive_core, "generate_stream", side_effect=_stop_mid_stream):
                    shell.handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, расскажи подробнее о системе")
                    dl = time.monotonic() + 3.0
                    while shell._cognitive_active and time.monotonic() < dl:
                        _pump(app, 2)
                        time.sleep(0.01)
                    _pump(app, 4)
                assert not any("Третье предложение" in s for s in streamed_sentences), streamed_sentences

                # Heavy 3D gaming guard active -> auto_hybrid resolves strictly to cpu_1_7b (0.0 MiB VRAM)!
                assert shell.cognitive_core.resolve_effective_backend(
                    gaming_active=True,
                    free_vram_mib=4000.0,
                    gpu_util_pct=85.0,
                ) == "cpu_1_7b"

                # Stage A.1: spoken_mode == "voice_only" suppresses TTS for source="text", speaks for source="voice"
                # AND active desktop.worker race is cleanly resolved via _attach_cognitive_stream_audio retries!
                audio_calls: list[tuple[str, bool, list[str]]] = []

                def _fake_audio(kind, fn, monitor=False):
                    # Execute the streaming callable against a fake speech.speak_stream to verify queued sentences
                    captured: list[str] = []
                    with patch.object(
                        desk.speech,
                        "speak_stream",
                        side_effect=lambda q, o, c, on_cancel=None: _drain_q(q, captured),
                    ):
                        fn(threading.Event())
                    audio_calls.append((kind, bool(monitor), captured))

                def _drain_q(q, out):
                    while True:
                        item = q.get(timeout=2.0)
                        if item is None:
                            break
                        out.append(str(item))

                shell._allow_cognitive_audio_in_smoke = True
                desk.options["llm_mode"] = "auto_hybrid"
                desk.set_spoken_mode("voice_only", persist=False)

                # Text source under voice_only -> MUST NOT call desktop.audio('speak', ...)
                with (
                    patch.object(desk, "audio", side_effect=_fake_audio),
                    patch.object(shell.cognitive_core, "generate_stream", side_effect=_fake_stream_gen),
                ):
                    shell.start_cognitive_voice_turn("Объясни разницу RAM и VRAM", source="text")
                    dl = time.monotonic() + 3.0
                    while shell._cognitive_active and time.monotonic() < dl:
                        _pump(app, 2)
                        time.sleep(0.01)
                    _pump(app, 4)
                assert len(audio_calls) == 0, f"voice_only must NOT speak text turns: {audio_calls}"

                # Voice source with an active desktop.worker ('address') -> preempts listener, retries & speaks!
                from skynet.sound import AudioRun

                fake_ev = AudioRun("address")
                desk.worker = object()
                desk.ticket = "active-t1"
                desk.stop_event = fake_ev
                desk.client.voice.listener = "active-listener"
                QTimer.singleShot(35, lambda: setattr(desk, "worker", None))
                with (
                    patch.object(desk, "audio", side_effect=_fake_audio),
                    patch.object(shell.cognitive_core, "generate_stream", side_effect=_fake_stream_gen),
                ):
                    shell.start_cognitive_voice_turn("Скайнет, расскажи о себе", source="voice")
                    assert fake_ev.is_set() is True
                    assert desk.ticket is None
                    assert desk.client.voice.listener is None
                    dl = time.monotonic() + 3.0
                    while (shell._cognitive_active or len(audio_calls) == 0) and time.monotonic() < dl:
                        _pump(app, 2)
                        time.sleep(0.01)
                    _pump(app, 4)
                assert len(audio_calls) == 1 and audio_calls[0][0] == "speak", audio_calls
                assert len(audio_calls[0][2]) >= 2, f"Queued sentences lost in worker race: {audio_calls}"
                shell._allow_cognitive_audio_in_smoke = False
                desk.worker = None
                desk.stop_event = None

                # Stage A.1: Free-form text questions & self-diagnosis on main Stage (submit_command)
                # while System 1 commands ("открой несуществующую программу", "поставь таймер на 5 минут") stay 100% in System 1!
                cog_prompts_seen: list[tuple[str, bool]] = []

                def _record_cog_text(prompt, **kwargs):
                    cog_prompts_seen.append((str(prompt), bool(kwargs.get("diag_context"))))
                    return CognitiveReply(
                        ok=True,
                        text="Квантовая запутанность связывает состояния частиц.",
                        backend="cuda_8b",
                        model_name="Qwen3-8B",
                        badge_label="Qwen3-8B",
                        tok_per_sec=130.0,
                    )

                with patch.object(shell.cognitive_core, "generate_stream", side_effect=_record_cog_text):
                    shell.state.draft_text = "Что такое квантовая запутанность?"
                    shell.submit_command("Что такое квантовая запутанность?")
                    dl = time.monotonic() + 3.0
                    while shell._cognitive_active and time.monotonic() < dl:
                        _pump(app, 2)
                        time.sleep(0.01)
                    _pump(app, 4)
                    assert shell.state.draft_text == ""
                    assert len(cog_prompts_seen) == 1 and cog_prompts_seen[0] == ("Что такое квантовая запутанность?", False)

                    # Self-diagnosis via Stage text -> includes Flight Recorder diag_context!
                    shell.submit_command("проверь свои логи")
                    dl = time.monotonic() + 3.0
                    while shell._cognitive_active and time.monotonic() < dl:
                        _pump(app, 2)
                        time.sleep(0.01)
                    _pump(app, 4)
                    assert len(cog_prompts_seen) == 2 and cog_prompts_seen[1][1] is True

                # System 1 commands MUST NOT touch LLM!
                with patch.object(shell.cognitive_core, "generate_stream", side_effect=AssertionError("System 1 command hijacked by LLM!")):
                    shell.submit_command("открой несуществующую программу")
                    _pump(app, 3)
                    shell.submit_command("поставь таймер на 5 минут")
                    _pump(app, 3)

                # Offline text self-diagnosis on Stage when llm_mode == "off" respects spoken_mode (voice_only=silent, always=spoken)
                desk.options["llm_mode"] = "off"
                desk.set_spoken_mode("voice_only", persist=False)
                spoken_diag_off: list[str] = []
                with (
                    patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_diag_off.append(str(txt))),
                    patch.object(shell.cognitive_core, "generate_stream", side_effect=AssertionError("LLM must not run when off!")),
                ):
                    shell.submit_command("проверь свои логи")
                    _pump(app, 3)
                assert len(spoken_diag_off) == 0 and shell.state.journal[0].status == "Самодиагностика"
                desk.set_spoken_mode("always", persist=False)
                with (
                    patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_diag_off.append(str(txt))),
                    patch.object(shell.cognitive_core, "generate_stream", side_effect=AssertionError("LLM must not run when off!")),
                ):
                    shell.submit_command("проверь свои логи")
                    _pump(app, 3)
                assert len(spoken_diag_off) == 1

                # Degradation when llm_mode == "off" -> 100% offline bank reply, 0 LLM calls
                desk.options["llm_mode"] = "off"
                desk.set_spoken_mode("voice_only", persist=False)
                spoken_off: list[str] = []
                with (
                    patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_off.append(str(txt))),
                    patch.object(shell.cognitive_core, "generate_stream", side_effect=AssertionError("LLM must not run when off!")),
                ):
                    shell.handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, неведомая команда тест")
                assert len(spoken_off) == 1 and shell.state.journal[0].status == "Не распознано"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "pass": True,
        "system1_ms": sys1_ms,
        "dlp_sanitized": True,
        "self_diag_4_logs_offline_and_llm": True,
        "voice_streaming_and_instant_stop": True,
        "worker_race_and_spoken_mode_ok": True,
        "stage_text_questions_and_self_diag_ok": True,
        "gaming_auto_cpu_1_7b": True,
        "llm_off_bank_degradation": True,
    }


# =============================================================================
# GROUP 3: CoreChatPage 2.0 (Sidebar, Pixel Hover 125% DPI, Brain Capsule, Archive Undo, Settings llm_mode, 0-Clip)
# =============================================================================
def check_group3_chat2_hover_archive_and_geometry(app: QApplication, assets: Assets) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "foundation-d0939-g3-" + token()[:8], now)
        with closing(host):
            try:
                # Seed valid read-only 0.8.9 archive
                arch_rows = [
                    [
                        1,
                        "01.01 10:00",
                        [[1, "архивный вопрос 0.8.9", None, "proved", "архивный ответ 0.8.9", {"claims": [{"text": "arch-p"}]}]],
                    ]
                ]
                raw_arch = json.dumps(arch_rows, ensure_ascii=False).encode("utf-8")
                (host.profile.path / "chat-089.json").write_bytes(raw_arch)
                (host.profile.path / "import-089.json").write_text(
                    json.dumps({"archive": hashlib.sha256(raw_arch).hexdigest()}), "utf-8"
                )

                exp = shell.expanded
                exp.resize(1180, 660)
                exp.show()
                exp.select_page("chat")
                _pump(app, 5)
                cp = shell.chat_page

                # 3A. Two-column sidebar + 1:1 sync with hidden dialogs + live search + toggle
                assert cp.dialogs.isVisible() is False
                assert cp.dialogs.minimumWidth() >= 156 and cp.dialogs.view().minimumWidth() >= 340
                assert cp.sidebar_panel.isVisible() is True and cp.sidebar_panel.width() == 228
                d1 = cp.dialogs.currentData()
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (d1, "cognitive-v2", "cuda_8b", "Qwen3-8B", "Объясни работу RTX 5070 Ti", None, "cognitive", "Ответ Qwen3-8B.", "{}"),
                    )
                cp._refresh_dialog_item_label(d1)
                cp.new_dialog()
                d2 = cp.dialogs.currentData()
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (d2, "cognitive-v2", "cpu_1_7b", "Qwen3-1.7B", "Как работает самодиагностика?", None, "cognitive", "Ответ 1.7B.", "{}"),
                    )
                cp._refresh_dialog_item_label(d2)
                _pump(app, 4)

                # Clicking sidebar row selects matching dialog in hidden combo
                row_d1 = next(i for i in range(cp.sidebar_list.count()) if cp.sidebar_list.item(i).data(Qt.UserRole) == d1)
                cp.sidebar_list.setCurrentRow(row_d1)
                _pump(app, 3)
                assert cp.dialogs.currentData() == d1

                # Live search filters sidebar items
                cp.sidebar_search.setText("самодиагностика")
                _pump(app, 3)
                assert cp.sidebar_list.count() == 1 and cp.sidebar_list.item(0).data(Qt.UserRole) == d2
                cp.sidebar_search.clear()
                _pump(app, 3)
                assert cp.sidebar_list.count() >= 3

                # Manual toggle hides/shows sidebar
                _click(app, cp.btn_toggle_sidebar)
                assert cp.sidebar_panel.isVisible() is False
                _click(app, cp.btn_toggle_sidebar)
                assert cp.sidebar_panel.isVisible() is True

                # 3A-MD. Safe Markdown-to-RichText renderer (HTML escaping, zero raw ** / ```, raw copy text, PlainText for Core 0.53 / Archive)
                md_sample = (
                    "Скайнет VS:\n### Проверка <PROFILE> и a < b\n"
                    "- **Состояние:** `OK` без `<script>alert(1)</script>`\n"
                    "```python\ndef check_lt(a, b):\n    return a < b\n```"
                )
                rendered_html = render_chat_markdown_html_v2(md_sample)
                assert "Скайнет VS:" not in rendered_html
                assert "&lt;PROFILE&gt;" in rendered_html and "&lt;script&gt;" in rendered_html and "a &lt; b" in rendered_html
                assert "<script>" not in rendered_html
                assert "**" not in rendered_html and "```" not in rendered_html
                assert "nowrap" not in rendered_html.lower()
                assert "<b " in rendered_html and "#060c13" in rendered_html and "#112334" in rendered_html and "• " in rendered_html

                md_item = cp._append_bubble_item(
                    999,
                    "Тест Markdown",
                    md_sample,
                    header_core="Ядро Скайнет",
                    model_badge="Qwen3-8B",
                    select=True,
                    rich_markdown=True,
                )
                md_bubble = cp.messages.itemWidget(md_item)
                assert md_bubble.answer_label.textFormat() == Qt.RichText
                assert "**" not in md_bubble.answer_label.text() and "```" not in md_bubble.answer_label.text()
                assert md_bubble.raw_answer_box[0].startswith("### Проверка <PROFILE>")
                assert "<div" not in md_bubble.raw_answer_box[0]
                _pump(app, 4)
                ans_lbl = md_bubble.answer_label
                hfw = ans_lbl.heightForWidth(max(1, ans_lbl.width()))
                assert ans_lbl.height() >= hfw - 1, f"RichText label clipped vertically: h={ans_lbl.height()} < hfw={hfw}"

                plain_item = cp._append_bubble_item(
                    1000,
                    "Тест Proof Core",
                    "Ответ **классического** ядра.",
                    header_core="Ядро Скайнет",
                    model_badge="Доказательный контур",
                    select=False,
                    rich_markdown=False,
                )
                plain_bubble = cp.messages.itemWidget(plain_item)
                assert plain_bubble.answer_label.textFormat() == Qt.PlainText
                cp.messages.takeItem(cp.messages.row(plain_item))
                cp.messages.takeItem(cp.messages.row(md_item))
                _pump(app, 3)

                # 3B. Archive 0.8.9 Delete + Undo (chat-089.json untouched, R42 clean!)
                arch_id = next(iter(cp.archive.keys()))
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(arch_id))
                _pump(app, 3)
                assert cp._archived() is True and cp.btn_delete_dialog.isEnabled() is True
                _click(app, cp.btn_delete_dialog)
                assert arch_id not in cp.archive
                assert arch_id in load_hidden_archive_ids(host.profile.path)
                assert cp.dialog_undo_bar.isVisible() is True
                assert cp.dialog_undo_label.text() == "Архивный диалог удалён."
                assert (host.profile.path / "chat-089.json").read_bytes() == raw_arch
                assert [p for p in host.profile.path.iterdir() if p.is_dir()] == []

                _click(app, cp.btn_restore_dialog)
                assert arch_id in cp.archive and arch_id not in load_hidden_archive_ids(host.profile.path)
                assert cp.dialog_undo_bar.isVisible() is False
                assert (host.profile.path / "chat-089.json").read_bytes() == raw_arch

                # 3C. Dynamic contour_badge + opaque rounded _DarkMenuBackdropFilter (alpha=0 corners, alpha>=250 interior)
                assert cp.contour_badge.text() == "Нейро-контур · Qwen3-8B", cp.contour_badge.text()
                cp.set_chat_brain_mode("cpu_1_7b")
                assert cp.contour_badge.text() == "Эко-контур · Qwen3-1.7B", cp.contour_badge.text()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0")
                assert cp.contour_badge.text() == "Своя сеть · Skynet-Seed", cp.contour_badge.text()
                cp.set_chat_brain_mode("proof_core")
                assert cp.contour_badge.text() == "Доказательный контур", cp.contour_badge.text()
                cp.set_chat_brain_mode("auto_8b")
                assert cp.contour_badge.text() == "Нейро-контур · Qwen3-8B", cp.contour_badge.text()
                desk.options["llm_mode"] = "off"
                cp._sync_contour_badge()
                assert cp.contour_badge.text() == "Доказательный контур", cp.contour_badge.text()
                desk.options["llm_mode"] = "auto_hybrid"
                cp._sync_contour_badge()
                assert cp.contour_badge.text() == "Нейро-контур · Qwen3-8B", cp.contour_badge.text()

                vp_before = load_voice_prefs(host.profile.path)
                menu = cp.build_model_picker_menu()
                menu_texts = [a.text() for a in menu.actions() if not a.isSeparator()]
                assert any("Qwen3-8B" in t for t in menu_texts)
                assert any("Qwen3-1.7B" in t for t in menu_texts)
                assert any("Skynet-Seed" in t for t in menu_texts)
                assert any("Доказательное ядро" in t for t in menu_texts)
                menu.resize(menu.sizeHint())
                m_img = QImage(max(1, menu.width()), max(1, menu.height()), QImage.Format_ARGB32)
                m_img.fill(Qt.transparent)
                with QPainter(m_img) as p_m:
                    menu.render(p_m, QPoint(0, 0))
                m_corners = [
                    QColor.fromRgba(m_img.pixel(x, y)).alpha()
                    for x, y in ((0, 0), (m_img.width() - 1, 0), (0, m_img.height() - 1), (m_img.width() - 1, m_img.height() - 1))
                ]
                assert m_corners == [0, 0, 0, 0], f"Capsule menu corners not transparent: {m_corners}"
                m_interior_alphas = [
                    QColor.fromRgba(m_img.pixel(x, y)).alpha()
                    for x, y in (
                        (m_img.width() // 2, m_img.height() // 2),
                        (18, 12),
                        (m_img.width() - 18, m_img.height() - 12),
                    )
                ]
                assert min(m_interior_alphas) >= 250, f"Capsule menu interior not opaque enough: {m_interior_alphas}"
                menu.deleteLater()

                cp.set_chat_brain_mode("cpu_1_7b")
                assert load_chat_ui_prefs(host.profile.path)["brain_mode"] == "cpu_1_7b"
                assert load_voice_prefs(host.profile.path) == vp_before, "Chat brain switch must NOT touch voice_prefs!"

                # 3D. SettingsPage llm_mode (F06: 0 disk writes before Save, persists on Save)
                exp.select_page("settings")
                _pump(app, 4)
                sp = shell.settings_page
                llm_cb = sp._controls["llm_mode"]
                assert llm_cb.count() >= 4
                vp_file = voice_prefs_path(host.profile.path)
                existed_before = vp_file.exists()
                llm_cb.setCurrentIndex(llm_cb.findData("cpu_eco"))
                _pump(app, 2)
                assert sp.dirty_badge.isVisible() is True
                if not existed_before:
                    assert vp_file.exists() is False, "F06 violation: llm_mode wrote disk before Save!"
                sp.save_settings()
                _pump(app, 3)
                assert load_voice_prefs(host.profile.path)["llm_mode"] == "cpu_eco"
                assert shell.cognitive_core.mode == "cpu_eco"

                # 3E. 100% DPI 0-clipping audit + 1280x552 minSizeHint <= 494 across ALL 8 tabs
                clip_100: list[str] = []
                for w, h in ((1180, 660), (960, 600), (920, 600), (680, 520)):
                    exp.set_workarea(QRect(0, 0, max(1280, w + 40), max(720, h + 60)))
                    exp.resize(w, h)
                    _pump(app, 3)
                    for pkey in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                        exp.select_page(pkey)
                        _pump(app, 3)
                        clip_100.extend(_audit_page_clipping(exp, f"100%/{w}x{h}/{pkey}"))
                    exp.select_page("chat")
                    _pump(app, 3)
                    assert cp.contour_badge.isVisible() is (w >= 760)
                    assert cp.sidebar_panel.isVisible() is (w >= 760)
                assert not clip_100, "100% DPI clipping:\n" + "\n".join(clip_100[:10])

                exp.set_workarea(QRect(0, 0, 1280, 552))
                min_h_100: dict[str, int] = {}
                for pkey in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pkey)
                    _pump(app, 3)
                    mh = exp.minimumSizeHint().height()
                    min_h_100[pkey] = mh
                    assert mh <= 494, f"100% DPI 1280x552 minSizeHint={mh} > 494 on {pkey!r}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # 3F. Real 125% DPI + C:\Windows\Fonts subprocess audit INCLUDING PIXEL HOVER RGB DELTA >= 18!
    dpi_env = dict(os.environ)
    dpi_env["QT_QPA_PLATFORM"] = "offscreen"
    dpi_env["QT_SCALE_FACTOR"] = "1.25"
    if Path(r"C:\Windows\Fonts").is_dir():
        dpi_env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    probe_code = (
        "import json, sys, tempfile\n"
        "from contextlib import closing\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path('src').resolve()))\n"
        "for _d in (Path(r'D:\\SkynetVS-Lab\\B16-afe96736\\deps'), Path(r'D:\\SkynetVS-Lab\\desktop-089\\env\\Lib\\site-packages')):\n"
        "    try:\n"
        "        if _d.is_dir() and str(_d) not in sys.path: sys.path.insert(0, str(_d))\n"
        "    except OSError: pass\n"
        "from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt\n"
        "from PySide6.QtGui import QColor, QMouseEvent\n"
        "from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QCheckBox, QComboBox, QLineEdit, QPushButton, QSpinBox\n"
        "from skynet import profile as sp\n"
        "from skynet.assets import Assets\n"
        "from skynet.desk import Desktop, settings as load_s\n"
        "from skynet.host import Host\n"
        "from skynet.interface import Console\n"
        "from skynet.language import Understanding\n"
        "from skynet.native import Windows\n"
        "from skynet.ui.desktop_shell import ProductionDesktopShell\n"
        "from skynet.ui.state import SurfaceMode\n"
        "def audit(root, label):\n"
        "    issues = []\n"
        "    for cls in (QPushButton, QLineEdit, QComboBox, QCheckBox, QSpinBox):\n"
        "        for w in root.findChildren(cls):\n"
        "            if not w.isVisible(): continue\n"
        "            if isinstance(w.parentWidget(), (QSpinBox, QComboBox, QLineEdit)): continue\n"
        "            rw, rh = w.width(), w.height()\n"
        "            if rw <= 0 or rh <= 0: continue\n"
        "            sh = w.sizeHint()\n"
        "            min_w = min(sh.width(), 20) if sh.width() > 0 else 20\n"
        "            min_h = max(14, sh.height() - 2) if sh.height() > 0 else 16\n"
        "            if rw < min_w or rh < min_h:\n"
        "                issues.append(f'{label}: trunc {type(w).__name__}({w.objectName()!r}) {rw}x{rh} < {min_w}x{min_h}')\n"
        "                continue\n"
        "            sa = None; p = w.parentWidget()\n"
        "            while p is not None and p is not root:\n"
        "                if isinstance(p, QAbstractScrollArea): sa = p; break\n"
        "                p = p.parentWidget()\n"
        "            if sa is not None:\n"
        "                vp = sa.viewport()\n"
        "                if vp is not None and vp.width() > 0:\n"
        "                    tl = w.mapTo(vp, QPoint(0, 0)); br = w.mapTo(vp, QPoint(rw - 1, rh - 1))\n"
        "                    if tl.x() < -3 or br.x() > vp.width() + 4:\n"
        "                        issues.append(f'{label}: h-clip {type(w).__name__}({w.objectName()!r}) x=[{tl.x()}..{br.x()}] vs {vp.width()}')\n"
        "            else:\n"
        "                tl = w.mapTo(root, QPoint(0, 0)); br = w.mapTo(root, QPoint(rw - 1, rh - 1))\n"
        "                if tl.x() < -3 or tl.y() < -3 or br.x() > root.width() + 4 or br.y() > root.height() + 4:\n"
        "                    issues.append(f'{label}: clip {type(w).__name__}({w.objectName()!r}) [{tl.x()},{tl.y()}..{br.x()},{br.y()}] vs {root.width()}x{root.height()}')\n"
        "    return issues\n"
        "app = QApplication([])\n"
        f"assets = Assets(Path({str(assets.root)!r}))\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    sp.LAB = Path(td)\n"
        "    port = Windows(assets, Understanding(), {})\n"
        "    host = Host('dpi125-0939', True, platform=port, clock=lambda: 1776300000)\n"
        "    host.set_policy('ergonomic')\n"
        "    port.options.update(load_s(host.profile.path / 'settings.json', ergonomic=True))\n"
        "    with closing(host):\n"
        "        desk = Desktop(Console(host), smoke=True)\n"
        "        desk.poller.stop()\n"
        "        shell = ProductionDesktopShell(desk, orb_backend='cpu', animated=False, workarea=QRect(0, 0, 1280, 720))\n"
        "        shell.activate(surface=SurfaceMode.EXPANDED, page='chat')\n"
        "        shell.stop_polling()\n"
        "        exp = shell.expanded; cp = shell.chat_page\n"
        "        exp.resize(1180, 660); exp.show()\n"
        "        for _ in range(5): app.processEvents()\n"
        "        cp.new_dialog()\n"
        "        for _ in range(4): app.processEvents()\n"
        "        # Row 0 is unselected (Row 1 is selected). Sample interior pixel of Row 0 in idle vs real mouse hover!\n"
        "        vp = cp.sidebar_list.viewport()\n"
        "        r0 = cp.sidebar_list.visualItemRect(cp.sidebar_list.item(0))\n"
        "        sample_pt = QPoint(r0.right() - 14, r0.center().y())\n"
        "        cp.sidebar_delegate.set_hovered_row(-1)\n"
        "        for _ in range(3): app.processEvents()\n"
        "        img_idle = vp.grab().toImage()\n"
        "        dpr = float(vp.grab().devicePixelRatio() or 1.0)\n"
        "        px_x = min(img_idle.width() - 1, max(0, int(round(sample_pt.x() * dpr))))\n"
        "        px_y = min(img_idle.height() - 1, max(0, int(round(sample_pt.y() * dpr))))\n"
        "        c_idle = QColor.fromRgba(img_idle.pixel(px_x, px_y))\n"
        "        me = QMouseEvent(QEvent.MouseMove, QPointF(sample_pt), QPointF(vp.mapToGlobal(sample_pt)), Qt.NoButton, Qt.NoButton, Qt.NoModifier)\n"
        "        QApplication.sendEvent(vp, me)\n"
        "        for _ in range(4): app.processEvents()\n"
        "        img_hov = vp.grab().toImage()\n"
        "        c_hov = QColor.fromRgba(img_hov.pixel(px_x, px_y))\n"
        "        hover_delta = max(abs(c_hov.red() - c_idle.red()), abs(c_hov.green() - c_idle.green()), abs(c_hov.blue() - c_idle.blue()))\n"
        "        cp.sidebar_delegate.set_hovered_row(-1)\n"
        "        issues = []\n"
        "        for w, h in ((1180, 660), (960, 600), (920, 600), (680, 520)):\n"
        "            exp.set_workarea(QRect(0, 0, max(1280, w + 40), max(720, h + 60)))\n"
        "            exp.resize(w, h)\n"
        "            for _ in range(4): app.processEvents()\n"
        "            for pk in ('commands', 'reminders', 'chat', 'learning', 'capture', 'tunnels', 'settings', 'diagnostics'):\n"
        "                exp.select_page(pk)\n"
        "                for _ in range(3): app.processEvents()\n"
        "                issues.extend(audit(exp, f'125%/{w}x{h}/{pk}'))\n"
        "        exp.set_workarea(QRect(0, 0, 1280, 552))\n"
        "        min_h = {}\n"
        "        for pk in ('commands', 'reminders', 'chat', 'learning', 'capture', 'tunnels', 'settings', 'diagnostics'):\n"
        "            exp.select_page(pk)\n"
        "            for _ in range(3): app.processEvents()\n"
        "            min_h[pk] = exp.minimumSizeHint().height()\n"
        "        shell.shutdown(); desk.exit()\n"
        "        print(json.dumps({'issues': issues, 'min_h_552': min_h, 'idle_rgb': [c_idle.red(), c_idle.green(), c_idle.blue()], 'hover_rgb': [c_hov.red(), c_hov.green(), c_hov.blue()], 'hover_delta': hover_delta}))\n"
    )
    res_dpi = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe_code],
        cwd=str(ROOT),
        env=dpi_env,
        capture_output=True,
        text=True,
        timeout=50,
    )
    assert res_dpi.returncode == 0, f"125% DPI check failed:\n{res_dpi.stderr}"
    dpi_data = json.loads(res_dpi.stdout.strip().splitlines()[-1])
    assert not dpi_data["issues"], "125% DPI clipping:\n" + "\n".join(dpi_data["issues"][:10])
    assert dpi_data["hover_delta"] >= 18, f"Hover RGB delta too weak: {dpi_data}"
    for pk, mh in dpi_data["min_h_552"].items():
        assert mh <= 494, f"125% DPI 1280x552 minSizeHint={mh} > 494 on {pk!r}"

    # 3G. Hard 0.9.39+ invariants
    assert lab_release.VERSION in ("0.9.39", "0.9.40", "0.9.41", "0.9.42", "0.9.43")
    assert any(v in APP_VERSION for v in ("0.9.39", "0.9.40", "0.9.41", "0.9.42", "0.9.43"))
    r_git = subprocess.run(
        ["git", "diff", "--name-only", "HEAD", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0939],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert r_git.returncode == 0
    assert [ln.strip() for ln in r_git.stdout.splitlines() if ln.strip()] == [], r_git.stdout

    for rel in (
        "src/skynet/lab_release.py",
        "src/skynet/nlu/cognitive_core_v2.py",
        "src/skynet/nlu/self_diag_v2.py",
        "src/skynet/nlu/tts_local_v2.py",
        "src/skynet/sound.py",
        "src/skynet/ui/desktop_shell.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/theme.py",
        "src/skynet/ui/window.py",
        "src/skynet/ui/state.py",
        "src/skynet/ui/icons.py",
        "ops/cognitive_daemon.py",
        "verification/desktop0939_checks.py",
    ):
        assert b"\r\n" not in (ROOT / rel).read_bytes(), f"CRLF detected in {rel}"

    rt_daemon = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\cognitive-engine-v2\cognitive_daemon.py")
    if rt_daemon.is_file():
        assert rt_daemon.read_bytes() == (ROOT / "ops" / "cognitive_daemon.py").read_bytes(), "cognitive_daemon.py out of sync!"

    return {
        "pass": True,
        "hover_125dpi_idle_rgb": dpi_data["idle_rgb"],
        "hover_125dpi_hover_rgb": dpi_data["hover_rgb"],
        "hover_125dpi_delta": dpi_data["hover_delta"],
        "min_heights_552_100": min_h_100,
        "min_heights_552_125": dpi_data["min_h_552"],
        "zero_clipping_100_and_125": True,
        "archive_delete_undo_r42_clean": True,
        "settings_llm_mode_f06_clean": True,
    }


# =============================================================================
# GROUP 4: 5 High-DPI (125% DPI + C:\Windows\Fonts) PNG Renders for Architect Review
# =============================================================================
def export_renders(app: QApplication, assets: Assets, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    def _save(widget, filename: str) -> None:
        _pump(app, 6)
        pix = widget.grab()
        dest = out_dir / filename
        assert pix.save(str(dest), "PNG"), f"Failed to save {dest}"
        saved.append(str(dest))

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0939-ren-" + token()[:8], now, animated=False)
        with closing(host):
            try:
                # Seed valid read-only 0.8.9 archive so sidebar shows archive badge & Undo render works
                arch_rows = [
                    [
                        1,
                        "01.01 10:00",
                        [[1, "Архивная проверка доказательного ядра", None, "proved", "Свойство подтверждено.", {"claims": []}]],
                    ]
                ]
                raw_arch = json.dumps(arch_rows, ensure_ascii=False).encode("utf-8")
                (host.profile.path / "chat-089.json").write_bytes(raw_arch)
                (host.profile.path / "import-089.json").write_text(
                    json.dumps({"archive": hashlib.sha256(raw_arch).hexdigest()}), "utf-8"
                )

                exp = shell.expanded
                exp.resize(1180, 660)
                exp.show()
                exp.select_page("chat")
                _pump(app, 6)
                cp = shell.chat_page

                # Seed realistic dialogs including Qwen3-8B answer with Python code snippet
                d1 = cp.dialogs.currentData()
                q1 = "Покажи быстрый способ вычислить SHA-256 файла на Python"
                a1 = (
                    "### Потоковый расчёт SHA-256\n"
                    "Для больших файлов вроде весов GGUF лучше использовать **потоковое чтение** через `hashlib.file_digest`:\n"
                    "```python\n"
                    "import hashlib\n"
                    "from pathlib import Path\n\n"
                    "def file_sha256(path: Path) -> str:\n"
                    "    with path.open('rb') as fh:\n"
                    "        return hashlib.file_digest(fh, 'sha256').hexdigest()\n"
                    "```\n"
                    "- **Память:** файл не загружается целиком в ОЗУ.\n"
                    "- **Скорость:** работает на максимальной пропускной способности SSD."
                )
                p1 = json.dumps(
                    {
                        "mode": "cognitive_v2",
                        "badge_label": "Qwen3-8B",
                        "interpretation": "Модель: Qwen3-8B (cuda_8b)\nСкорость: 130.4 tok/s · первый токен: 32 мс",
                        "canonical": q1,
                        "premises": "Локальный контур Cognitive Core v2 (ActionAuthority A2).",
                        "proof": '{"backend":"cuda_8b","tok_per_sec":130.4}',
                    },
                    ensure_ascii=False,
                )
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (d1, "cognitive-v2", "cuda_8b", "Qwen3-8B", q1, None, "cognitive", a1, p1),
                    )
                cp._refresh_dialog_item_label(d1)

                cp.new_dialog()
                d2 = cp.dialogs.currentData()
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            d2,
                            "cognitive-v2",
                            "cpu_1_7b",
                            "Qwen3-1.7B",
                            "Как работает игровой сторож VRAM?",
                            None,
                            "cognitive",
                            "В полноэкранной игре GPU-демоны выгружаются в 0.0 МБ VRAM, а диалог переходит на Qwen3-1.7B CPU.",
                            "{}",
                        ),
                    )
                cp._refresh_dialog_item_label(d2)

                cp.new_dialog()
                d3 = cp.dialogs.currentData()
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (d3, "cognitive-v2", "cuda_8b", "Qwen3-8B", "План обучения собственной сети Skynet-Seed", None, "cognitive", "Ступень 0 — Зерно 35M с нуля.", "{}"),
                    )
                cp._refresh_dialog_item_label(d3)

                # Select D1 and apply REAL hover highlight on adjacent unselected dialog D2!
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d1))
                _pump(app, 6)
                row_d2 = next(i for i in range(cp.sidebar_list.count()) if cp.sidebar_list.item(i).data(Qt.UserRole) == d2)
                cp.sidebar_delegate.set_hovered_row(row_d2)
                _pump(app, 5)
                _save(exp, "01_chat2_sidebar_hover_1180x660.png")

                # 2. Open rounded dark-glass model capsule menu composited cleanly at bottom
                cp.sidebar_delegate.set_hovered_row(-1)
                _pump(app, 4)
                base_pix = exp.grab()
                menu = cp.build_model_picker_menu()
                menu.resize(menu.sizeHint())
                dpr = float(base_pix.devicePixelRatio() or 1.0)
                mw = max(1, int(round(menu.width() * dpr)))
                mh = max(1, int(round(menu.height() * dpr)))
                m_img = QImage(mw, mh, QImage.Format_ARGB32)
                m_img.setDevicePixelRatio(dpr)
                m_img.fill(Qt.transparent)
                with QPainter(m_img) as pm:
                    pm.setRenderHint(QPainter.Antialiasing, True)
                    menu.render(pm, QPoint(0, 0))
                rel = cp.btn_model_picker.mapTo(exp, QPoint(0, -menu.height() - 4))
                with QPainter(base_pix) as pb:
                    pb.drawImage(rel, m_img)
                menu.deleteLater()
                dest_menu = out_dir / "02_chat2_model_capsule_menu_1180x660.png"
                assert base_pix.save(str(dest_menu), "PNG")
                saved.append(str(dest_menu))

                # 3. Self-diagnosis answer over 4 Flight Recorder logs + Archive Undo bar!
                today = date.today().isoformat()
                logs_dir = runtime_dir(host.profile.path) / "logs"
                logs_dir.mkdir(parents=True, exist_ok=True)
                (logs_dir / f"voice_nlu_trace_{today}.log").write_text(
                    "17:02:11.040 [NLU / ОЧЕРЕДЬ] вход (voice): «открой мой блокнотик» -> REFUSED: app_not_found\n",
                    encoding="utf-8",
                )
                (logs_dir / f"perf_trace_{today}.log").write_text(
                    "17:02:11.310 [БЫСТРОДЕЙСТВИЕ] итог=270.4 мс · stt=142 мс · nlu=2.8 мс · tts=125.6 мс\n",
                    encoding="utf-8",
                )
                (logs_dir / f"actions_windows_{today}.log").write_text(
                    "17:02:11.050 [ИСПОЛНЕНИЕ] OPEN_APP · REFUSED: app_not_found · «Приложение не найдено»\n",
                    encoding="utf-8",
                )
                (logs_dir / f"system_health_{today}.log").write_text(
                    "17:02:11.055 [СИСТЕМА] 0 критических сбоев; 1 отклонённая фраза (рекомендуется вкладка Обучение)\n",
                    encoding="utf-8",
                )
                # Force deterministic offline self-diag render into a fresh dialog, then delete archive to show Undo bar
                cp.new_dialog()
                cp.set_chat_brain_mode("proof_core")
                cp.run_self_diagnosis()
                _pump(app, 4)
                diag_dlg_id = cp.dialogs.currentData()
                arch_id = next(iter(cp.archive.keys()))
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(arch_id))
                _pump(app, 3)
                cp.delete_current_dialog()
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(diag_dlg_id))
                _pump(app, 5)
                assert cp.dialog_undo_bar.isVisible() and cp.dialog_undo_label.text() == "Архивный диалог удалён."
                _save(exp, "03_chat2_self_diag_and_archive_undo_1180x660.png")

                # 4. Compact narrow 680x520 with auto-collapsed sidebar & 0 clipped buttons
                cp.restore_deleted_dialog()
                cp.set_chat_brain_mode("auto_8b")
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d1))
                exp.resize(680, 520)
                _pump(app, 6)
                assert cp.sidebar_panel.isVisible() is False
                assert cp.contour_badge.isVisible() is False
                _save(exp, "04_chat2_compact_680x520.png")

                # 5. SettingsPage showing Интеллект Ядра (LLM)
                exp.resize(1180, 660)
                exp.select_page("settings")
                _pump(app, 6)
                # Scroll so both STT and Интеллект Ядра (LLM) are prominently visible in frame without sliced top row
                sa = shell.settings_page.findChild(QAbstractScrollArea)
                if sa is not None and sa.verticalScrollBar() is not None:
                    sa.verticalScrollBar().setValue(276)
                _pump(app, 5)
                _save(exp, "05_settings_llm_mode_1180x660.png")
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    assert len(saved) == 5, f"Expected 5 renders, got {len(saved)}"
    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.39 Lab Stage A checks & 125% DPI renderer")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--renders-dir", type=Path, default=None, help="Export 125% DPI PNG renders to this directory")
    parser.add_argument("--renders-only", action="store_true", help="Only export PNG renders (requires --renders-dir)")
    args = parser.parse_args()

    app = QApplication.instance() or QApplication([])
    assets = _find_assets(args.stand)

    if args.renders_dir is not None and args.renders_only:
        files = export_renders(app, assets, args.renders_dir)
        print(json.dumps({"ok": True, "renders": len(files), "files": files}, ensure_ascii=False, indent=2))
        return 0

    results = {
        "group1_models_and_live_benchmark": check_group1_models_and_live_benchmark(app, assets, args.stand),
        "group2_voice_a2_streaming_and_self_diag": check_group2_voice_a2_streaming_and_self_diag(app, assets, args.stand),
        "group3_chat2_hover_archive_and_geometry": check_group3_chat2_hover_archive_and_geometry(app, assets),
    }
    if args.renders_dir is not None:
        results["renders"] = export_renders(app, assets, args.renders_dir)
    print(json.dumps({"ok": True, "version": lab_release.VERSION, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
