"""Desktop 0.9.33 Lab (`build89-lab-0933`) comprehensive Stage A verification suite (offscreen, 0 live Win11 capture):

Group 1 — Branded Native Host `SkynetVSEngine.exe` & Sidecar Wiring:
  - Reproducible C++17 `/Brepro` compilation of `ops/engine_host.cpp` (`ENGINE_HOST_SHA256`), PE x64 (`0x8664`),
    embedded `RT_GROUP_ICON` / `RT_ICON` resources and `VS_VERSION_INFO` (`FileDescription == "SkynetVS Neural Engine"`).
  - `--probe-version` (`SkynetVSEngine 0.9.33`), strict CLI validation exit codes (`2`, `3`).
  - Real in-process launch of `.venv\\Scripts\\python.exe` with `-I -B` flags proving `sys.prefix == .venv`,
    `.venv\\Lib\\site-packages` in `sys.path`, `os.getpid() == proc.pid` (`0` child `python.exe` stub processes),
    clean JSON-lines stdin/stdout exchange and `rc == 0`.
  - `SKYNETVS_ENGINE_HOST_EXE=0` / `"disabled"` clean fallback + end-to-end `SttDaemonProcess` & `ESpeechDaemonClient`
    hosting (`proc.pid == worker_pid`, `len(live_pids) == 1`, `hosted_by_engine_exe`).

Group 2 — Universal GPU HUD (`NVIDIA + AMD Radeon + Intel Arc / iGPU`):
  - `_shorten_gpu_name` across NVIDIA, AMD Radeon discrete/iGPU, Intel Arc/Iris Xe/UHD.
  - Stage 1 NVML priority over integrated Ryzen graphics; Stage 2 DXGI 1.4 primary adapter selection (skipping
    `Microsoft Basic Render Driver` / `Flags & 2` and `0` `OSError` on `DXGI_ERROR_NOT_FOUND`).
  - AMD `ADL2` (`_AmdAdlGpuReader`): `sensor[19]` (`ACTIVITY_GFX`), temperature fallback `(9 [EDGE], 28 [GFX], 29 [SOC])`,
    `ADL2_Adapter_VRAMUsage_Get` for discrete `RX 7800 XT` and integrated `Radeon 780M`.
  - Intel `Arc A770` & `Iris Xe` (`gpu_backend == "dxgi"`, PDH failure `0xC0000BC8` fallback to `QueryVideoMemoryInfo`).
  - `ExpandedWindow.apply_stage_telemetry` rendering for NVIDIA, AMD Radeon, Intel Iris Xe (`"iGPU"` tag) with
    `0` clipping at `1180x660`, `920x600`, `680x520` across `100%`, `125%`, `150%` DPI scale factors.

Group 3 — `VramGovernorV2`, Hardware `Tier 0..3`, Laptop Battery Instinct & Release 0.9.33 Invariants:
  - `_SYSTEM_POWER_STATUS` ABI (`c_ubyte` x4 + `DWORD` x2 = 12 B), desktop shield (`AC=1, Flag=128, Pct=255` ->
    `on_battery=False, battery_percent=None`), laptop on battery (`AC=0, Flag=1, Pct=68` -> `on_battery=True, 68%`).
  - `classify_hardware_tier_v2` (`Tier 0..3`), `VramGovernorV2.effective_idle_park_sec` (`1200->15->1200`, `0->15->0`),
    `should_evict_peer_before_wake` (`Tier <= 2`, `< 9 GiB VRAM`).
  - `Orb.set_eco_fps(True/False)` (`33 ms <-> 16 ms`, `0 FPS` hidden), `ProductionDesktopShell._sync_power_profile`
    (Orb FPS, `_stage_telemetry_timer` `1000 <-> 2500 ms`, `set_gpu_idle_park_sec` without mutating `voice_prefs.json`,
    `[СИСТЕМА]` startup hardware profile & AC <-> Battery transitions).
  - `SettingsPage` `eco_battery_mode` checkbox (`F06` isolation, `R39` atomic save, `R42` clean `foundation-*`,
    strict `bool` validation) + Hard 0.9.33 release invariants.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import closing
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt" and Path(r"C:\Windows\Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = Path(__file__).resolve().parent.parent
for _rel in ("src", "ops"):
    _p = str(ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

_stand_for_deps = Path(r"D:\SkynetVS-Lab\B16-afe96736")
for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 1 < len(sys.argv):
        _stand_for_deps = Path(sys.argv[_i + 1])
        break
for _dep_cand in (
    _stand_for_deps / "deps",
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.insert(0, str(_dep_cand))

from PySide6.QtCore import QRect
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

import media as ops_media
from skynet import lab_release
from skynet import profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import Desktop, settings as desk_settings
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.stt_local_v2 import LocalNeuralSttEngine, SttDaemonProcess, SttResult
from skynet.nlu.tts_local_v2 import (
    DEFAULT_ECO_BATTERY_MODE,
    ESpeechDaemonClient,
    LocalNeuralTtsEngine,
    load_voice_prefs,
    save_voice_prefs,
    voice_prefs_path,
)
from skynet.nlu.vram_governor_v2 import (
    DEFAULT_BATTERY_IDLE_CAP_SEC,
    ENGINE_HOST_SHA256,
    VramGovernorV2,
    _SYSTEM_POWER_STATUS,
    build_engine_launch_cmd,
    classify_hardware_tier_v2,
    discover_engine_host_exe,
    parse_system_power_status_v2,
    read_system_power_status_v2,
)
from skynet.profile import runtime_dir, token as profile_token
from skynet.sound import Speech
from skynet.ui.desktop_shell import (
    ProductionDesktopShell,
    _ADLAdapterInfo,
    _AmdAdlGpuReader,
    _DxgiUniversalGpuReader,
    _PcHardwareSampler,
    _select_primary_dxgi_adapter,
    _shorten_gpu_name,
)
from skynet.ui.orb import Orb
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import StageTelemetrySnapshot, SurfaceMode, UIState
from skynet.ui.window import ExpandedWindow
from skynet.voice import get_voice_trace


FROZEN_PATHS_14 = (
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
EXTRA_FROZEN_0933 = (
    "src/skynet/recording.py",
    "src/skynet/services.py",
)


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _verify_pe_x64_and_resources(exe_path: Path) -> dict[str, object]:
    raw = exe_path.read_bytes()
    assert len(raw) > 1024 and raw[:2] == b"MZ", "Missing MZ header"
    pe_off = struct.unpack_from("<I", raw, 0x3C)[0]
    sig, machine = struct.unpack_from("<4sH", raw, pe_off)
    assert sig == b"PE\x00\x00", f"Invalid PE signature: {sig!r}"
    assert machine == 0x8664, f"Expected AMD64 (0x8664), got 0x{machine:04x}"

    # Verify VS_VERSION_INFO strings via Windows version.dll
    ver = ctypes.WinDLL("version", use_last_error=True)
    ver.GetFileVersionInfoSizeW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD))
    ver.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    ver.GetFileVersionInfoW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
    ver.GetFileVersionInfoW.restype = wintypes.BOOL
    ver.VerQueryValueW.argtypes = (
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_uint),
    )
    ver.VerQueryValueW.restype = wintypes.BOOL

    dummy = wintypes.DWORD(0)
    sz = int(ver.GetFileVersionInfoSizeW(str(exe_path), ctypes.byref(dummy)))
    assert sz > 0, "Missing VS_VERSION_INFO resource in SkynetVSEngine.exe"
    buf = (ctypes.c_byte * sz)()
    assert ver.GetFileVersionInfoW(str(exe_path), 0, sz, ctypes.byref(buf))

    def _qstr(key: str) -> str:
        ptr = ctypes.c_void_p(0)
        ln = ctypes.c_uint(0)
        ok = ver.VerQueryValueW(
            ctypes.byref(buf),
            rf"\StringFileInfo\040904b0\{key}",
            ctypes.byref(ptr),
            ctypes.byref(ln),
        )
        assert ok and ptr.value and ln.value > 0, f"Missing version string {key}"
        return ctypes.wstring_at(ptr.value, max(0, int(ln.value) - 1))

    file_desc = _qstr("FileDescription")
    prod_name = _qstr("ProductName")
    orig_name = _qstr("OriginalFilename")
    file_ver = _qstr("FileVersion")
    assert file_desc == "SkynetVS Neural Engine", f"Unexpected FileDescription: {file_desc!r}"
    assert prod_name == "SkynetVS", f"Unexpected ProductName: {prod_name!r}"
    assert orig_name == "SkynetVSEngine.exe", f"Unexpected OriginalFilename: {orig_name!r}"
    assert file_ver == "0.9.33.0", f"Unexpected FileVersion: {file_ver!r}"

    # Verify embedded ICON resource (RT_GROUP_ICON == 14, ID == 1) via LoadLibraryExW(LOAD_LIBRARY_AS_DATAFILE)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.LoadLibraryExW.argtypes = (wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD)
    k32.LoadLibraryExW.restype = wintypes.HMODULE
    k32.FindResourceW.argtypes = (wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p)
    k32.FindResourceW.restype = wintypes.HRSRC
    k32.FreeLibrary.argtypes = (wintypes.HMODULE,)
    k32.FreeLibrary.restype = wintypes.BOOL
    hmod = k32.LoadLibraryExW(str(exe_path), None, 0x00000002)
    assert hmod, "LoadLibraryExW(LOAD_LIBRARY_AS_DATAFILE) failed"
    try:
        hres_group_icon = k32.FindResourceW(hmod, ctypes.c_void_p(1), ctypes.c_void_p(14))
        assert hres_group_icon, "Missing RT_GROUP_ICON resource ID=1 in SkynetVSEngine.exe"
    finally:
        k32.FreeLibrary(hmod)

    return {
        "size_bytes": len(raw),
        "file_description": file_desc,
        "file_version": file_ver,
        "has_group_icon": True,
    }


# =============================================================================
# GROUP 1: Branded Native Host `SkynetVSEngine.exe` & Sidecar Wiring
# =============================================================================
def test_group_1_engine_host_and_sidecar_wiring(stand: Path) -> dict:
    cpp_path = ROOT / "ops" / "engine_host.cpp"
    gov_path = ROOT / "src" / "skynet" / "nlu" / "vram_governor_v2.py"
    assert b"\r\n" not in cpp_path.read_bytes(), "CRLF in ops/engine_host.cpp"
    assert b"\r\n" not in gov_path.read_bytes(), "CRLF in src/skynet/nlu/vram_governor_v2.py"

    assert ops_media.ENGINE_HOST_SHA256 == ENGINE_HOST_SHA256, (
        f"ENGINE_HOST_SHA256 desync: ops/media.py={ops_media.ENGINE_HOST_SHA256} vs vram_governor_v2.py={ENGINE_HOST_SHA256}"
    )

    cpp_txt = cpp_path.read_text(encoding="utf-8")
    for sym in (
        "__PYVENV_LAUNCHER__",
        "SetEnvironmentVariableW",
        "_wputenv_s",
        "SetDllDirectoryW",
        "SetDllDirectoryW(nullptr)",
        "LOAD_WITH_ALTERED_SEARCH_PATH",
        "MB_ERR_INVALID_CHARS",
        "CP_ACP",
        "Py_Main",
        "--probe-version",
        "--python-exe",
    ):
        assert sym in cpp_txt, f"Missing {sym!r} in ops/engine_host.cpp"

    py_venv = (ROOT / ".venv" / "Scripts" / "python.exe").resolve()
    assert py_venv.is_file(), f"Missing repo venv python: {py_venv}"

    with tempfile.TemporaryDirectory(prefix="d0933-eh-", dir=stand) as td_str:
        td = Path(td_str).resolve(strict=True)
        w1 = td / "b1"
        w2 = td / "b2"
        w1.mkdir()
        w2.mkdir()
        exe1 = ops_media.compile_engine_host(w1)
        exe2 = ops_media.compile_engine_host(w2)
        sha1 = hashlib.sha256(exe1.read_bytes()).hexdigest()
        sha2 = hashlib.sha256(exe2.read_bytes()).hexdigest()
        assert sha1 == sha2 == ops_media.ENGINE_HOST_SHA256, (
            f"Determinism/SHA mismatch: {sha1} vs {sha2} vs {ops_media.ENGINE_HOST_SHA256}"
        )
        pe_info = _verify_pe_x64_and_resources(exe1)

        stand_eh = stand / "assets" / ops_media.ENGINE_HOST_PATH
        if stand_eh.is_file() and stand.name != "B16-afe96736":
            assert hashlib.sha256(stand_eh.read_bytes()).hexdigest() == ops_media.ENGINE_HOST_SHA256

        # --probe-version
        r_ver = subprocess.run(
            [str(exe1), "--probe-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=15,
        )
        assert r_ver.returncode == 0, f"--probe-version failed: rc={r_ver.returncode} err={r_ver.stderr!r}"
        assert r_ver.stdout == "SkynetVSEngine 0.9.33\n", repr(r_ver.stdout)

        # CLI validation errors
        r_bad = subprocess.run(
            [str(exe1), "--role", "invalid", "--", "-c", "pass"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=10,
        )
        assert r_bad.returncode == 2
        r_missing = subprocess.run(
            [str(exe1), "--python-exe", str(td / "missing_python.exe"), "--", "-c", "pass"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=10,
        )
        assert r_missing.returncode == 3

        # Real in-process execution of `.venv\Scripts\python.exe -I -B` with JSON-lines pipe
        echo_py = td / "echo_inproc.py"
        echo_py.write_text(
            "import json, os, sys\n"
            "print(json.dumps({'event':'ready','pid':os.getpid(),'prefix':sys.prefix,'path':sys.path}), flush=True)\n"
            "for line in sys.stdin:\n"
            "    req = json.loads(line)\n"
            "    if req.get('cmd') == 'ping':\n"
            "        print(json.dumps({'event':'pong','id':req.get('id'),'pid':os.getpid(),'ok':True}), flush=True)\n"
            "    elif req.get('cmd') in ('shutdown', 'park'):\n"
            "        break\n",
            encoding="utf-8",
        )
        proc = subprocess.Popen(
            [str(exe1), "--python-exe", str(py_venv), "--role", "stt", "--", "-I", "-B", str(echo_py)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            ready = json.loads(proc.stdout.readline().strip())
            assert ready["event"] == "ready"
            assert int(ready["pid"]) == int(proc.pid), (
                f"Expected in-process PID match (0 child python.exe), got child={ready['pid']} vs host={proc.pid}"
            )
            assert Path(ready["prefix"]).resolve() == (ROOT / ".venv").resolve(), ready["prefix"]
            assert any(
                Path(p).resolve() == (ROOT / ".venv" / "Lib" / "site-packages").resolve()
                for p in ready["path"]
                if p and Path(p).exists()
            ), f".venv site-packages missing under -I: {ready['path']}"
            proc.stdin.write(json.dumps({"cmd": "ping", "id": "p1"}) + "\n")
            proc.stdin.flush()
            pong = json.loads(proc.stdout.readline().strip())
            assert pong == {"event": "pong", "id": "p1", "pid": proc.pid, "ok": True}, pong
            proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
            proc.stdin.flush()
            proc.stdin.close()
            rc = proc.wait(timeout=15)
            assert rc == 0, f"Expected rc=0, got {rc}, stderr={proc.stderr.read()!r}"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

        # SKYNETVS_ENGINE_HOST_EXE discovery & disable fallback
        with patch.dict(os.environ, {"SKYNETVS_ENGINE_HOST_EXE": "0"}):
            assert discover_engine_host_exe(assets_root=w1) is None
            cmd_fb, hosted_fb = build_engine_launch_cmd(py_venv, echo_py, ["--a", "1"], role="stt", assets_root=w1)
            assert hosted_fb is False and cmd_fb[0] == str(py_venv)
        with patch.dict(os.environ, {"SKYNETVS_ENGINE_HOST_EXE": "disabled"}):
            assert discover_engine_host_exe(assets_root=w1) is None
        with patch.dict(os.environ, {"SKYNETVS_ENGINE_HOST_EXE": str(exe1)}):
            assert discover_engine_host_exe() == exe1
            cmd_eh, hosted_eh = build_engine_launch_cmd(py_venv, echo_py, ["--a", "1"], role="tts")
            assert hosted_eh is True and cmd_eh[:6] == [str(exe1), "--python-exe", str(py_venv), "--role", "tts", "--"]

        # [A.1-2] Tampered binary SHA-256 rejection & anti-symlink protection (clean fallback to py_exe)
        tampered_dir = td / "tampered_assets"
        tampered_dir.mkdir()
        tampered_exe = tampered_dir / ops_media.ENGINE_HOST_PATH
        raw_bytes = bytearray(exe1.read_bytes())
        raw_bytes[-1] ^= 0xFF
        tampered_exe.write_bytes(bytes(raw_bytes))
        clean_env = {k: v for k, v in os.environ.items() if k != "SKYNETVS_ENGINE_HOST_EXE"}
        with patch.dict(os.environ, clean_env, clear=True):
            assert discover_engine_host_exe(assets_root=tampered_dir) is None, "Tampered SkynetVSEngine.exe must be rejected"
            cmd_t, hosted_t = build_engine_launch_cmd(py_venv, echo_py, ["--a", "1"], role="stt", assets_root=tampered_dir)
            assert hosted_t is False and cmd_t[0] == str(py_venv)
            assert discover_engine_host_exe(assets_root=w1) == exe1
        with patch.dict(os.environ, {"SKYNETVS_ENGINE_HOST_EXE": str(tampered_exe)}):
            assert discover_engine_host_exe() is None, "Tampered SKYNETVS_ENGINE_HOST_EXE must be rejected"
        with patch.dict(os.environ, {"SKYNETVS_ENGINE_HOST_EXE": str(exe1)}), patch.object(
            Path, "is_symlink", return_value=True
        ):
            assert discover_engine_host_exe() is None, "Symlink SkynetVSEngine.exe must be rejected"
        with patch.dict(os.environ, clean_env, clear=True), patch.object(Path, "is_symlink", return_value=True):
            assert discover_engine_host_exe(assets_root=w1) is None, "Symlink candidate in assets_root must be rejected"

        # End-to-end SttDaemonProcess & ESpeechDaemonClient hosting via SkynetVSEngine.exe + assets_root propagation
        fake_w_dir = td / "whisper_model"
        fake_w_dir.mkdir()
        (fake_w_dir / "model.bin").write_bytes(b"stub")
        stt_man = td / "stt_manifest.json"
        stt_man.write_text(
            json.dumps({
                "python_exe": str(py_venv),
                "daemon_script": str(echo_py),
                "whisper_model_dir": str(fake_w_dir),
            }),
            encoding="utf-8",
        )
        tts_man = td / "tts_manifest.json"
        tts_man.write_text(
            json.dumps({
                "python_exe": str(py_venv),
                "daemon_script": str(echo_py),
            }),
            encoding="utf-8",
        )

        # Verify direct assets_root propagation through LocalNeuralSttEngine & LocalNeuralTtsEngine without env override
        with patch.dict(os.environ, clean_env, clear=True):
            stt_eng = LocalNeuralSttEngine(mode="whisper_gpu", manifest_path=stt_man, assets_root=w1)
            try:
                ok_s, _cold = stt_eng.whisper_worker.ensure_started(deadline=time.monotonic() + 15.0)
                assert ok_s is True
                assert stt_eng.whisper_worker.hosted_by_engine_exe is True
                assert stt_eng.whisper_worker._proc is not None and stt_eng.whisper_worker.worker_pid == stt_eng.whisper_worker._proc.pid
                assert len(stt_eng.whisper_worker.live_pids) == 1, stt_eng.whisper_worker.live_pids
            finally:
                stt_eng.close()

            tts_eng = LocalNeuralTtsEngine(assets_root=w1, manifest_path=tts_man, idle_park_sec=1200.0)
            try:
                assert tts_eng.daemon.ensure_started() is True
                assert tts_eng.daemon.hosted_by_engine_exe is True
                assert tts_eng.daemon._proc is not None and tts_eng.daemon.pid == tts_eng.daemon._proc.pid
                assert len(tts_eng.daemon.live_pids) == 1, tts_eng.daemon.live_pids
            finally:
                tts_eng.close()

        with patch.dict(os.environ, {"SKYNETVS_ENGINE_HOST_EXE": "0"}):
            tts_fb = ESpeechDaemonClient(manifest_path=tts_man, assets_root=w1, idle_park_sec=1200.0)
            try:
                assert tts_fb.ensure_started() is True
                assert tts_fb.hosted_by_engine_exe is False
            finally:
                tts_fb.close()

    return {
        "engine_host_sha256": ops_media.ENGINE_HOST_SHA256,
        "pe_info": pe_info,
        "inprocess_pid_and_venv_verified": True,
        "tamper_and_symlink_rejected": True,
        "assets_root_stt_tts_hosted_and_fallback_ok": True,
    }


# =============================================================================
# GROUP 2: Universal GPU HUD (`NVIDIA + AMD Radeon + Intel Arc / iGPU`)
# =============================================================================
class _FakeAmdAdlDll:
    """In-memory mock of atiadlxx.dll verifying ADL2 sensor[19], temp (9/28/29), and VRAMUsage_Get."""

    def __init__(self, adapters: list[tuple[int, int, str]], *, gfx_util: int, temps: dict[int, int], vram_mb: int):
        self._adapters = adapters
        self._gfx_util = gfx_util
        self._temps = temps
        self._vram_mb = vram_mb
        self.destroyed = False

    def ADL2_Main_Control_Create(self, _cb, _enum, ctx_ptr):
        ctx_ptr._obj.value = 0x12345
        return 0

    def ADL2_Main_Control_Destroy(self, _ctx):
        self.destroyed = True
        return 0

    def ADL2_Adapter_NumberOfAdapters_Get(self, _ctx, num_ptr):
        num_ptr._obj.value = len(self._adapters)
        return 0

    def ADL2_Adapter_AdapterInfo_Get(self, _ctx, arr, _size):
        for i, (a_idx, vendor, name) in enumerate(self._adapters):
            arr[i].iSize = ctypes.sizeof(_ADLAdapterInfo)
            arr[i].iAdapterIndex = a_idx
            arr[i].iVendorID = vendor
            arr[i].iBusNumber = i + 1
            arr[i].strAdapterName = name.encode("latin-1")
        return 0

    def ADL2_New_QueryPMLogData_Get(self, _ctx, _a_idx, pm_ptr):
        pm = pm_ptr._obj
        pm.sensors[19].supported = 1
        pm.sensors[19].value = self._gfx_util
        for sid, val in self._temps.items():
            pm.sensors[sid].supported = 1
            pm.sensors[sid].value = val
        return 0

    def ADL2_Adapter_VRAMUsage_Get(self, _ctx, _a_idx, out_ptr):
        out_ptr._obj.value = self._vram_mb
        return 0


class _FailingPdhDll:
    """Mock PDH DLL returning PDH_CSTATUS_NO_OBJECT (0xC0000BC8) to test clean DXGI fallback."""

    def PdhOpenQueryW(self, _ds, _ud, q_ptr):
        q_ptr._obj.value = 0x7777
        return 0

    def PdhAddEnglishCounterW(self, _q, _path, _ud, _c_ptr):
        return 0xC0000BC8

    def PdhCloseQuery(self, _q):
        return 0


def test_group_2_universal_gpu_hud_and_zero_clip() -> dict:
    app = _ensure_app()

    # 2A. Brand shortening across NVIDIA, AMD Radeon, Intel Arc / Iris Xe / UHD
    brand_cases = {
        "NVIDIA GeForce RTX 5070 Ti": "RTX 5070 Ti",
        "AMD Radeon RX 7800 XT": "RX 7800 XT",
        "AMD Radeon(TM) 780M": "Radeon 780M",
        "AMD Radeon(TM) Graphics": "Radeon iGPU",
        "Intel(R) Arc(TM) A770 Graphics": "Arc A770",
        "Intel(R) Arc(TM) B580 Graphics": "Arc B580",
        "Intel(R) Iris(R) Xe Graphics": "Iris Xe",
        "Intel(R) UHD Graphics 770": "UHD 770",
        "Intel(R) UHD Graphics": "Intel UHD",
    }
    for raw_name, expected in brand_cases.items():
        got = _shorten_gpu_name(raw_name)
        assert got == expected, f"_shorten_gpu_name({raw_name!r}) -> {got!r} (expected {expected!r})"

    # 2B. DXGI primary adapter selector: ignores Microsoft Basic Render Driver (0x1414) & software flag (Flags & 2)
    synth_adapters = [
        {"index": 0, "description": "Microsoft Basic Render Driver", "vendor_id": 0x1414, "dedicated_vram_bytes": 0, "shared_mem_bytes": 16 * 1024**3, "flags": 2},
        {"index": 1, "description": "AMD Radeon(TM) Graphics", "vendor_id": 0x1002, "dedicated_vram_bytes": 485 * 1024**2, "shared_mem_bytes": 16 * 1024**3, "flags": 0},
        {"index": 2, "description": "AMD Radeon RX 7800 XT", "vendor_id": 0x1002, "dedicated_vram_bytes": 16 * 1024**3, "shared_mem_bytes": 16 * 1024**3, "flags": 0},
    ]
    winner = _select_primary_dxgi_adapter(synth_adapters)
    assert winner is not None and winner["description"] == "AMD Radeon RX 7800 XT", winner

    # Software-only list -> None
    assert _select_primary_dxgi_adapter([synth_adapters[0]]) is None

    # 2C. Stage 1 NVML priority on live machine + live DXGI fallback without OSError on DXGI_ERROR_NOT_FOUND
    hw_live = _PcHardwareSampler()
    try:
        s_live = hw_live.sample()
    finally:
        hw_live.shutdown()
    if s_live["nvml_available"]:
        assert s_live["gpu_backend"] == "nvml"
        assert s_live["gpu_telemetry_available"] is True
        assert s_live["gpu_is_integrated"] is False
        assert s_live["gpu_vram_total_mb"] > 4096.0

    hw_dxgi_live = _PcHardwareSampler(nvml_paths=("__definitely_missing_nvml_0933__.dll",))
    try:
        s_dxgi_live = hw_dxgi_live.sample()
    finally:
        hw_dxgi_live.shutdown()
    assert s_dxgi_live["nvml_available"] is False
    assert s_dxgi_live["gpu_telemetry_available"] is True
    assert s_dxgi_live["gpu_backend"] in ("dxgi", "adl2")
    assert s_dxgi_live["gpu_vram_total_mb"] > 0.0

    # 2D. AMD Radeon RX 7800 XT (ADL2: sensor[19]=44%, EDGE=61C, VRAMUsage=5120 MB)
    fake_adl_rx = _FakeAmdAdlDll(
        [(0, 0x1002, "AMD Radeon RX 7800 XT")],
        gfx_util=44,
        temps={9: 61, 28: 64, 29: 55},
        vram_mb=5120,
    )
    dx_rx = _DxgiUniversalGpuReader(
        adl_dll_loader=lambda _p: fake_adl_rx,
        dxgi_probe_fn=lambda: [
            {
                "index": 0,
                "description": "AMD Radeon RX 7800 XT",
                "vendor_id": 0x1002,
                "dedicated_vram_bytes": 16 * 1024**3,
                "shared_mem_bytes": 16 * 1024**3,
                "flags": 0,
                "query_vmem_fn": lambda seg: (2048 * 1024**2, 15 * 1024**3),
            }
        ],
    )
    hw_rx = _PcHardwareSampler(nvml_paths=("__missing__.dll",), dxgi_gpu_reader=dx_rx)
    try:
        s_rx = hw_rx.sample()
    finally:
        hw_rx.shutdown()
    assert fake_adl_rx.destroyed is True
    assert s_rx["nvml_available"] is False and s_rx["gpu_telemetry_available"] is True
    assert s_rx["gpu_backend"] == "adl2" and s_rx["gpu_is_integrated"] is False
    assert s_rx["gpu_name"] == "RX 7800 XT"
    assert s_rx["gpu_util_percent"] == 44.0 and s_rx["gpu_temp_c"] == 61
    assert s_rx["gpu_vram_used_mb"] == 5120.0 and s_rx["gpu_vram_total_mb"] == 16384.0

    # 2E. [A.1-3] AMD ADL2 temp fallback (SOC 29) & stable iGPU VRAM denominator across 300 MB -> 720 MB (zero 512 MB <-> 8 GB jump!)
    adl_vram_box = [300]
    fake_adl_soc = _FakeAmdAdlDll(
        [(0, 0x1002, "AMD Radeon(TM) 780M")],
        gfx_util=22,
        temps={29: 53},
        vram_mb=300,
    )
    dx_780m = _DxgiUniversalGpuReader(
        adl_dll_loader=lambda _p: fake_adl_soc,
        dxgi_probe_fn=lambda: [
            {
                "index": 0,
                "description": "AMD Radeon(TM) 780M",
                "vendor_id": 0x1002,
                "dedicated_vram_bytes": 512 * 1024**2,
                "shared_mem_bytes": 8 * 1024**3,
                "flags": 0,
                "query_vmem_fn": lambda seg: (adl_vram_box[0] * 1024**2, 8 * 1024**3),
            }
        ],
    )
    s_780m_low = dx_780m.sample()
    fake_adl_soc._vram_mb = 720
    adl_vram_box[0] = 720
    s_780m_high = dx_780m.sample()
    dx_780m.shutdown()
    assert s_780m_low["gpu_backend"] == "adl2" and s_780m_low["gpu_is_integrated"] is True
    assert s_780m_low["gpu_name"] == "Radeon 780M" and s_780m_low["gpu_temp_c"] == 53
    assert s_780m_low["gpu_vram_used_mb"] == 300.0 and s_780m_low["gpu_vram_total_mb"] == 8192.0, s_780m_low
    assert s_780m_high["gpu_vram_used_mb"] == 720.0 and s_780m_high["gpu_vram_total_mb"] == 8192.0, s_780m_high

    # 2F. Intel Arc A770 & Intel Iris Xe with failing PDH (0xC0000BC8) -> clean DXGI fallback + stable iGPU denominator
    iris_loc_box = [200]
    dx_iris = _DxgiUniversalGpuReader(
        pdh_dll_loader=lambda _p: _FailingPdhDll(),
        dxgi_probe_fn=lambda: [
            {
                "index": 0,
                "description": "Intel(R) Iris(R) Xe Graphics",
                "vendor_id": 0x8086,
                "dedicated_vram_bytes": 512 * 1024**2,
                "shared_mem_bytes": 8 * 1024**3,
                "flags": 0,
                "query_vmem_fn": lambda seg: (iris_loc_box[0] * 1024**2, 7680 * 1024**2) if seg == 0 else (100 * 1024**2, 0),
            }
        ],
    )
    s_iris_low = dx_iris.sample()
    iris_loc_box[0] = 620
    s_iris_high = dx_iris.sample()
    dx_iris.shutdown()
    assert s_iris_low["gpu_backend"] == "dxgi" and s_iris_low["gpu_is_integrated"] is True
    assert s_iris_low["gpu_name"] == "Iris Xe" and s_iris_low["gpu_temp_c"] is None
    assert s_iris_low["gpu_vram_used_mb"] == 300.0 and s_iris_low["gpu_vram_total_mb"] == 7680.0, s_iris_low
    assert s_iris_high["gpu_vram_used_mb"] == 720.0 and s_iris_high["gpu_vram_total_mb"] == 7680.0, s_iris_high

    # 2G. ExpandedWindow.apply_stage_telemetry for NVIDIA, AMD Radeon, Intel Iris Xe + 0 clipping at 100-150% DPI
    gpu_scenarios = [
        ("nvidia", StageTelemetrySnapshot(
            pc_cpu_name="RYZEN 7 9800X3D", pc_cpu_percent=18.0, pc_cpu_ghz=4.70, pc_cpu_temp_c=49,
            pc_ram_used_gb=15.4, pc_ram_total_gb=31.1, pc_ram_percent=49.5,
            gpu_name="RTX 5070 Ti", gpu_util_percent=24.0, gpu_temp_c=48,
            gpu_vram_used_mb=3200.0, gpu_vram_total_mb=16384.0,
            nvml_available=True, gpu_telemetry_available=True, gpu_backend="nvml", gpu_is_integrated=False,
        )),
        ("amd", StageTelemetrySnapshot(
            pc_cpu_name="RYZEN 9 7950X", pc_cpu_percent=22.0, pc_cpu_ghz=5.10, pc_cpu_temp_c=54,
            pc_ram_used_gb=14.0, pc_ram_total_gb=32.0, pc_ram_percent=43.8,
            gpu_name="RX 7800 XT", gpu_util_percent=44.0, gpu_temp_c=61,
            gpu_vram_used_mb=5120.0, gpu_vram_total_mb=16384.0,
            nvml_available=False, gpu_telemetry_available=True, gpu_backend="adl2", gpu_is_integrated=False,
        )),
        ("intel_igpu", StageTelemetrySnapshot(
            pc_cpu_name="CORE ULTRA 7 155H", pc_cpu_percent=12.0, pc_cpu_ghz=2.80, pc_cpu_temp_c=None,
            pc_ram_used_gb=9.2, pc_ram_total_gb=16.0, pc_ram_percent=57.5,
            gpu_name="Iris Xe", gpu_util_percent=9.0, gpu_temp_c=None,
            gpu_vram_used_mb=512.0, gpu_vram_total_mb=7680.0,
            nvml_available=False, gpu_telemetry_available=True, gpu_backend="dxgi", gpu_is_integrated=True,
            hardware_tier=1, on_battery=True, battery_percent=68, eco_battery_active=True,
        )),
    ]

    orig_font = QFont(app.font())
    base_pt = orig_font.pointSizeF() if orig_font.pointSizeF() > 0 else 9.0
    try:
        for dpi_pct in (100, 125, 150):
            scaled = QFont(orig_font)
            scaled.setPointSizeF(round(base_pt * (dpi_pct / 100.0), 1))
            app.setFont(scaled)
            win = ExpandedWindow()
            try:
                for width, height in ((1180, 660), (920, 600), (680, 520)):
                    win.set_workarea(QRect(0, 0, width, height))
                    win.resize(width, height)
                    win.show()
                    for tag, tel in gpu_scenarios:
                        st = UIState(
                            voice_state=VoiceState(Core.STANDBY, Mic.ADDRESS),
                            voice_allowed=True,
                            show_stage_hud=True,
                            pc_cpu_name=tel.pc_cpu_name,
                            telemetry=tel,
                        )
                        win.apply_state(st)
                        win.apply_stage_telemetry(st)
                        _pump(app, 3)

                        if tag == "nvidia":
                            assert "48 °C" in win.hud_gpu_temp.text()
                            assert "Питание:" not in win.hud_card_cpu.toolTip()
                        elif tag == "amd":
                            assert "61 °C" in win.hud_gpu_temp.text()
                            assert "5.0 ГБ" in win.hud_vram_value.text()
                        elif tag == "intel_igpu":
                            assert win.hud_gpu_temp.text() == "iGPU", win.hud_gpu_temp.text()
                            assert "Питание: батарея 68%" in win.hud_card_cpu.toolTip()
                            assert "Эко · 68%" in win.stage_hud_compact_pill.text()

                        # Zero-clipping geometry checks on visible HUD cards & compact pill
                        if win.hud_wing_right.isVisible():
                            for card in (win.hud_card_cpu, win.hud_card_ram, win.hud_card_gpu, win.hud_card_vram):
                                assert card.width() <= win.hud_wing_right.width() + 2
                            assert win.hud_gpu_cap.geometry().right() <= win.hud_gpu_temp.geometry().left() + 2, (
                                f"GPU header overlap at {width}x{height}@{dpi_pct}% ({tag}): "
                                f"cap={win.hud_gpu_cap.geometry()} temp={win.hud_gpu_temp.geometry()}"
                            )
                            assert win.hud_cpu_cap.geometry().right() <= win.hud_cpu_ai_badge.geometry().left() + 2, (
                                f"CPU header overlap at {width}x{height}@{dpi_pct}% ({tag})"
                            )
                        else:
                            assert win.stage_hud_compact_pill.isVisible()
                            assert win.stage_hud_compact_pill.width() <= win.width() + 2
            finally:
                win.close()
    finally:
        app.setFont(orig_font)

    return {
        "brand_cases_verified": len(brand_cases),
        "live_nvml_priority": bool(s_live["nvml_available"]),
        "live_dxgi_fallback_backend": s_dxgi_live["gpu_backend"],
        "amd_adl2_ok": True,
        "intel_igpu_dxgi_ok": True,
        "dpi_100_125_150_zero_clip": True,
    }


# =============================================================================
# GROUP 3: VramGovernorV2, Tier 0..3, Battery Instinct & Release 0.9.33 Invariants
# =============================================================================
def test_group_3_governor_battery_instinct_and_invariants(stand: Path) -> dict:
    app = _ensure_app()

    # 3A. SYSTEM_POWER_STATUS ABI & desktop PC shield
    assert ctypes.sizeof(_SYSTEM_POWER_STATUS) == 12
    for field_name, field_type in _SYSTEM_POWER_STATUS._fields_[:4]:
        assert field_type is ctypes.c_ubyte, f"{field_name} must be c_ubyte, got {field_type}"
    for field_name, field_type in _SYSTEM_POWER_STATUS._fields_[4:]:
        assert field_type is wintypes.DWORD, f"{field_name} must be DWORD, got {field_type}"

    desk_pwr = parse_system_power_status_v2(ac_line_status=1, battery_flag=128, battery_life_percent=255)
    assert desk_pwr == {
        "has_battery": False,
        "on_battery": False,
        "ac_online": True,
        "battery_percent": None,
        "battery_saver": False,
    }, desk_pwr

    laptop_bat = parse_system_power_status_v2(ac_line_status=0, battery_flag=1, battery_life_percent=68)
    assert laptop_bat["has_battery"] is True and laptop_bat["on_battery"] is True and laptop_bat["battery_percent"] == 68

    laptop_ac = parse_system_power_status_v2(ac_line_status=1, battery_flag=8, battery_life_percent=92)
    assert laptop_ac["has_battery"] is True and laptop_ac["on_battery"] is False and laptop_ac["battery_percent"] == 92

    live_pwr = read_system_power_status_v2()
    assert isinstance(live_pwr["has_battery"], bool) and isinstance(live_pwr["on_battery"], bool)

    # 3B. Hardware Tier 0..3 & VramGovernorV2 math
    assert classify_hardware_tier_v2(dedicated_vram_mb=16384.0, ram_total_gb=32.0, has_discrete_gpu=True) == (3, "tier3_flagship")
    assert classify_hardware_tier_v2(dedicated_vram_mb=8192.0, ram_total_gb=16.0, has_discrete_gpu=True) == (2, "tier2_gaming")
    assert classify_hardware_tier_v2(dedicated_vram_mb=512.0, ram_total_gb=16.0, has_discrete_gpu=False) == (1, "tier1_laptop_cpu")
    assert classify_hardware_tier_v2(dedicated_vram_mb=0.0, ram_total_gb=8.0, has_discrete_gpu=False) == (0, "tier0_eco")

    assert VramGovernorV2.effective_idle_park_sec(1200, on_battery=False, eco_battery_mode=True) == 1200
    assert VramGovernorV2.effective_idle_park_sec(1200, on_battery=True, eco_battery_mode=True) == DEFAULT_BATTERY_IDLE_CAP_SEC == 15
    assert VramGovernorV2.effective_idle_park_sec(0, on_battery=True, eco_battery_mode=True) == 15
    assert VramGovernorV2.effective_idle_park_sec(0, on_battery=False, eco_battery_mode=True) == 0
    assert VramGovernorV2.effective_idle_park_sec(1200, on_battery=True, eco_battery_mode=False) == 1200
    assert VramGovernorV2.should_evict_peer_before_wake(2, 8192.0, 1200.0) is True
    assert VramGovernorV2.should_evict_peer_before_wake(3, 16384.0, 1200.0) is False
    assert VramGovernorV2.should_evict_peer_before_wake(2, 8192.0, 0.0) is False

    # 3B-bis. [A.1-1] End-to-end Speech.evict_tts_before_stt_wake_if_needed() wired into LocalNeuralSttEngine
    evict_events: list[str] = []

    class _FakeTtsDaemon:
        def __init__(self) -> None:
            self.running = True
            self.is_parked = False

        def is_running(self) -> bool:
            return self.running

        def current_vram_mib(self) -> float:
            return 0.0 if self.is_parked else 1800.0

    class _FakeTtsEngine:
        def __init__(self) -> None:
            self.daemon = _FakeTtsDaemon()

        def park(self) -> None:
            evict_events.append("tts_park")
            self.daemon.is_parked = True

        def is_gpu_active(self) -> bool:
            return self.daemon.running and not self.daemon.is_parked

        def close(self) -> None:
            self.daemon.running = False

    speech_probe = Speech(Assets(stand / "assets"))
    try:
        fake_tts = _FakeTtsEngine()
        speech_probe._local_neural = fake_tts
        speech_probe.set_local_stt_mode("auto_hybrid")
        speech_probe.set_hardware_vram_profile(2, 8192.0)  # Tier 2 (8 GB VRAM)
        stt_probe = speech_probe.local_stt_engine()
        assert stt_probe._assets_root == (stand / "assets")
        assert stt_probe._before_gpu_wake_cb == speech_probe.evict_tts_before_stt_wake_if_needed

        whisper_running = [False]
        stt_probe._whisper.available = lambda: True  # type: ignore[method-assign]
        stt_probe._whisper.is_running = lambda: whisper_running[0]  # type: ignore[method-assign]
        stt_probe._whisper.is_ready = lambda: whisper_running[0]  # type: ignore[method-assign]

        def _fake_transcribe(pcm_bytes, **_kw):
            evict_events.append("whisper_transcribe")
            whisper_running[0] = True
            return SttResult(text="привет", backend="whisper_gpu", decode_ms=12.0, audio_s=0.5, wake_ms=50.0, cold_start=True)

        def _fake_ensure_started(deadline=0.0, cancel=None):
            evict_events.append("whisper_ensure_started")
            whisper_running[0] = True
            return (True, True)

        stt_probe._whisper.transcribe_pcm16 = _fake_transcribe  # type: ignore[method-assign]
        stt_probe._whisper.ensure_started = _fake_ensure_started  # type: ignore[method-assign]

        # 1) Cold Whisper wake via transcribe_pcm16 (auto_hybrid) on Tier 2 (8 GB) -> MUST park TTS BEFORE Whisper wakes
        res_ev = stt_probe.transcribe_pcm16(b"\x01\x00" * 400, gaming_active=False)
        assert res_ev is not None and res_ev.text == "привет"
        assert evict_events == ["tts_park", "whisper_transcribe"], evict_events

        # 1b) Cold Whisper wake via transcribe_pcm16 (whisper_gpu mode) on Tier 2 (8 GB) -> MUST park TTS BEFORE Whisper wakes
        evict_events.clear()
        whisper_running[0] = False
        fake_tts.daemon.is_parked = False
        stt_probe.set_mode("whisper_gpu")
        res_ev2 = stt_probe.transcribe_pcm16(b"\x01\x00" * 400, gaming_active=False)
        assert res_ev2 is not None and res_ev2.text == "привет"
        assert evict_events == ["tts_park", "whisper_transcribe"], evict_events
        stt_probe.set_mode("auto_hybrid")

        # 2) Already-running Whisper -> MUST NOT evict TTS again
        evict_events.clear()
        fake_tts.daemon.is_parked = False
        stt_probe.transcribe_pcm16(b"\x01\x00" * 400, gaming_active=False)
        assert evict_events == ["whisper_transcribe"], evict_events

        # 3) Cold Whisper wake via prewarm_async on Tier 2 (8 GB) -> MUST park TTS BEFORE ensure_started
        evict_events.clear()
        whisper_running[0] = False
        fake_tts.daemon.is_parked = False
        assert stt_probe.prewarm_async(gaming_active=False, timeout_s=5.0) is True
        t_wait = time.monotonic() + 5.0
        while stt_probe._prewarming and time.monotonic() < t_wait:
            time.sleep(0.01)
        assert evict_events == ["tts_park", "whisper_ensure_started"], evict_events

        # 4) Tier 3 (16 GB VRAM) -> MUST NOT evict TTS even on cold Whisper wake
        evict_events.clear()
        whisper_running[0] = False
        fake_tts.daemon.is_parked = False
        speech_probe.set_hardware_vram_profile(3, 16384.0)
        stt_probe.transcribe_pcm16(b"\x01\x00" * 400, gaming_active=False)
        assert evict_events == ["whisper_transcribe"], evict_events
    finally:
        speech_probe.close_local_stt()
        speech_probe.close_local_neural()

    # 3C. Orb.set_eco_fps(True/False) -> 33 ms <-> 16 ms on GPU, 0 FPS when hidden
    orb = Orb(side=96, backend="cpu", animated=True)
    try:
        orb.volume.software = False  # simulate GPU OpenGL orb cleanly offscreen
        orb.show()
        _pump(app, 2)
        assert orb.timer.isActive() and orb.timer.interval() == 16, orb.timer.interval()
        orb.set_eco_fps(True)
        assert orb.eco_fps is True and orb.timer.isActive() and orb.timer.interval() == 33, orb.timer.interval()
        orb.set_eco_fps(False)
        assert orb.eco_fps is False and orb.timer.isActive() and orb.timer.interval() == 16, orb.timer.interval()
        orb.hide()
        _pump(app, 2)
        assert not orb.timer.isActive(), "Hidden Orb must stay at 0 FPS"
    finally:
        orb.close()

    # 3D. ProductionDesktopShell AC <-> Battery transition + SettingsPage eco_battery_mode (F06/R39/R42)
    with (
        tempfile.TemporaryDirectory(prefix="d0933-ui-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
    ):
        assets = Assets(stand / "assets")
        now = [int(time.time())]
        pname = "desk-d0933-bat-" + profile_token()[:8]
        port = Windows(assets, Understanding(None), {})
        host = Host(pname, True, platform=port, clock=lambda: now[0])
        host.set_policy("ergonomic")
        port.options.update(desk_settings(host.profile.path / "settings.json", ergonomic=True))
        with closing(host):
            f_before = sorted(p.name for p in host.profile.path.iterdir())
            # Strict bool validation in voice_prefs.json
            save_voice_prefs(host.profile.path, gpu_idle_park_sec=1200, eco_battery_mode=True)
            assert load_voice_prefs(host.profile.path)["eco_battery_mode"] is True
            vp_file = voice_prefs_path(host.profile.path)
            for bad_val in ("false", 0, 1, None):
                doc = json.loads(vp_file.read_text(encoding="utf-8"))
                doc["eco_battery_mode"] = bad_val
                vp_file.write_text(json.dumps(doc), encoding="utf-8")
                assert load_voice_prefs(host.profile.path)["eco_battery_mode"] is DEFAULT_ECO_BATTERY_MODE
            save_voice_prefs(host.profile.path, gpu_idle_park_sec=1200, eco_battery_mode=True)

            vt = get_voice_trace()
            vt.clear()
            desk = Desktop(Console(host), smoke=False)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=True, workarea=QRect(0, 0, 1180, 660))
            try:
                shell.orb.volume.software = False
                with patch("skynet.nlu.vram_governor_v2.read_system_power_status_v2", return_value=desk_pwr):
                    shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
                    _pump(app, 4)

                # Startup [СИСТЕМА] hardware profile log line
                sys_logs = vt.tail_system()
                assert any("Профиль железа: Tier " in ln and "питание: сеть AC" in ln for ln in sys_logs), sys_logs
                assert shell._stage_telemetry_timer.interval() == 1000
                assert desk.speech._gpu_idle_park_sec == 1200
                assert shell.orb.eco_fps is False

                # Transition: AC -> Laptop Battery (68%) with eco_battery_mode=True
                shell._sync_power_profile(power_status=laptop_bat)
                assert shell._eco_battery_active is True
                assert shell.orb.eco_fps is True and shell.orb.timer.interval() == 33
                assert shell._stage_telemetry_timer.interval() == 2500
                assert desk.speech._gpu_idle_park_sec == 15
                # MUST NOT mutate saved user preference in options or voice_prefs.json!
                assert desk.options["gpu_idle_park_sec"] == 1200
                assert load_voice_prefs(host.profile.path)["gpu_idle_park_sec"] == 1200

                # Test 0 ("keep in memory") -> 15 on battery -> 0 on AC
                desk.options["gpu_idle_park_sec"] = 0
                shell._sync_power_profile(force=True, power_status=laptop_bat)
                assert desk.speech._gpu_idle_park_sec == 15 and desk.options["gpu_idle_park_sec"] == 0
                shell._sync_power_profile(power_status=laptop_ac)
                assert shell._eco_battery_active is False
                assert shell.orb.eco_fps is False and shell.orb.timer.interval() == 16
                assert shell._stage_telemetry_timer.interval() == 1000
                assert desk.speech._gpu_idle_park_sec == 0 and desk.options["gpu_idle_park_sec"] == 0

                # Verify [СИСТЕМА] logged both transitions
                sys_logs2 = vt.tail_system()
                assert any("Сеть AC -> Батарея (68%)" in ln for ln in sys_logs2), sys_logs2
                assert any("Батарея -> Сеть AC" in ln for ln in sys_logs2), sys_logs2

                # SettingsPage eco_battery_mode: F06 isolation + Reset + Save + R42
                shell.expanded.select_page("settings")
                _pump(app, 3)
                sp = shell.settings_page
                eco_chk = sp._controls["eco_battery_mode"]
                assert eco_chk.isChecked() is True
                eco_chk.setChecked(False)
                _pump(app, 2)
                assert sp.dirty_badge.isVisible() is True
                assert desk.options["eco_battery_mode"] is True, "F06 violated before Save!"
                assert load_voice_prefs(host.profile.path)["eco_battery_mode"] is True

                sp.reset_unsaved_changes()
                _pump(app, 2)
                assert eco_chk.isChecked() is True
                assert sp.dirty_badge.isVisible() is False

                eco_chk.setChecked(False)
                sp.save_settings()
                _pump(app, 3)
                assert desk.options["eco_battery_mode"] is False
                assert load_voice_prefs(host.profile.path)["eco_battery_mode"] is False
                # Verify SettingsPage eco_battery_mode checkbox label fits cleanly inside viewport across 680..1180 px
                for w_px, h_px in ((1180, 660), (920, 600), (680, 520)):
                    shell.expanded.resize(w_px, h_px)
                    _pump(app, 2)
                    vp_w = sp.scroll.viewport().width()
                    assert eco_chk.sizeHint().width() <= vp_w, (
                        f"eco_battery_mode label clipped at {w_px}x{h_px}: {eco_chk.sizeHint().width()} > {vp_w}"
                    )
                # R42: zero subdirectories and zero voice_prefs.json inside foundation-* (only settings.json allowed)
                after_entries = list(host.profile.path.iterdir())
                assert all(p.is_file() for p in after_entries), f"R42: subdirectory in foundation-*: {after_entries}"
                assert not (host.profile.path / "voice_prefs.json").exists(), "R42: voice_prefs.json inside foundation-*"
                extra_names = set(p.name for p in after_entries) - set(f_before)
                assert extra_names <= {"settings.json"}, f"R42: unexpected files in foundation-*: {extra_names}"
            finally:
                shell.shutdown()
                desk.close()

    # 3E. Hard Release 0.9.33+ Invariants
    assert lab_release.VERSION in ("0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39"), f"Expected VERSION in ('0.9.33'..'0.9.39'), got {lab_release.VERSION}"
    assert any(v in APP_VERSION for v in ("0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39")), f"Expected 0.9.33..0.9.39 in APP_VERSION, got {APP_VERSION}"

    proc = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0933],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    dirty_frozen = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    assert not dirty_frozen, f"Frozen paths modified: {dirty_frozen}"

    all_src_files = [p for p in (ROOT / "src").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    packaged_py_sources = [p for p in all_src_files if p.suffix == ".py" and p.name != "ui_lab.py"]
    top_py = sorted(p.name for p in (ROOT / "src" / "skynet").glob("*.py"))
    nlu_files = sorted(p.name for p in (ROOT / "src" / "skynet" / "nlu").iterdir() if p.is_file())
    assert len(all_src_files) in (101, 103), f"Expected 101 or 103 total files in src/, got {len(all_src_files)}"
    assert len(packaged_py_sources) in (90, 92), f"Expected 90 or 92 packaged .py sources in src/, got {len(packaged_py_sources)}"
    assert len(top_py) == 51, f"Expected 51 src/skynet/*.py, got {len(top_py)}"
    assert len(nlu_files) in (17, 19), f"Expected 17 or 19 src/skynet/nlu/*, got {len(nlu_files)}"

    banned_prod = {
        "psutil",
        "pynvml",
        "wmi",
        "nvidia_smi",
        "winring0",
        "numpy",
        "onnxruntime",
        "torch",
        "faster_whisper",
        "ctranslate2",
    }
    check_py_files = list((ROOT / "src" / "skynet" / "ui").rglob("*.py")) + [
        ROOT / "src" / "skynet" / "nlu" / "vram_governor_v2.py"
    ]
    for py_file in check_py_files:
        src_txt = py_file.read_text(encoding="utf-8")
        assert "winring0" not in src_txt.lower() and "nvidia-smi" not in src_txt.lower()
        tree = ast.parse(src_txt, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0].lower() not in banned_prod, f"{py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0].lower() not in banned_prod, f"{py_file}: {node.module}"

    for folder in ("src", "ops", "verification", "docs/project"):
        for f in (ROOT / folder).rglob("*"):
            if not f.is_file() or f.relative_to(ROOT).as_posix() == "verification/nlu_v2_corpus.json":
                continue
            if f.suffix in (".py", ".cpp", ".json", ".frag", ".vert", ".md"):
                assert b"\r\n" not in f.read_bytes(), f"CRLF detected in {f}"

    return {
        "power_abi_and_desktop_shield_ok": True,
        "tiers_0_to_3_and_governor_ok": True,
        "tier2_evict_tts_before_stt_wake_ok": True,
        "orb_eco_fps_33_16_ok": True,
        "shell_ac_battery_transition_ok": True,
        "settings_f06_r39_r42_ok": True,
        "version": lab_release.VERSION,
        "src_files": len(all_src_files),
        "packaged_py_sources": len(packaged_py_sources),
        "nlu_files": len(nlu_files),
        "frozen_diff_bytes": 0,
        "crlf_files": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.33 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    stand = args.stand.resolve()
    assert stand.is_dir(), f"Stand directory not found: {stand}"

    results = {
        "group1_engine_host_and_sidecar_wiring": test_group_1_engine_host_and_sidecar_wiring(stand),
        "group2_universal_gpu_hud_and_zero_clip": test_group_2_universal_gpu_hud_and_zero_clip(),
        "group3_governor_battery_instinct_and_invariants": test_group_3_governor_battery_instinct_and_invariants(stand),
    }
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("Desktop 0.9.33 Lab Stage A checks: ALL 3/3 GROUPS PASSED")
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
