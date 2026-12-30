"""Headless local neural Cognitive Core v2 sidecar daemon (Qwen3-8B / Qwen3.6-35B-A3B MoE / Qwen3-1.7B CPU / Seed).

Protocol: stdin/stdout JSON-lines (UTF-8), zero TCP ports, zero console windows, 100% offline.
Launched in-process under native `SkynetVSEngine.exe --role core` (zero child python.exe / llama-server.exe).
- `--backend cuda_8b`: Qwen3-8B-Q4_K_M fully offloaded to GPU (n_gpu_layers=-1, default n_ctx=4096,
  FlashAttention + Q8_0 quantized KV cache). Honest per-process DXGI VRAM self-reporting and 0.0 MiB VRAM
  parking: upon `park` command or `--idle-exit-sec` idle timeout, frees the model,
  emits `{"event":"parked","vram_mib":0.0}` and cleanly exits so WDDM releases 100% of GPU VRAM.
- `--backend moe_35b`: Qwen3.6-35B-A3B Sparse MoE (`35B` total / `3B` active, `Apache-2.0`) with dynamic
  hybrid GPU CUDA + Ryzen Zen4 DDR5 expert split (`n_cpu_moe` / `cpu_moe`) leaving >= 3.2 GiB free VRAM
  for speech engines & Windows, and parking cleanly to `0.0 MiB VRAM`.
- `--backend cpu_1_7b`: strictly disables CUDA (`CUDA_VISIBLE_DEVICES=""`) BEFORE importing llama_cpp,
  loads Qwen3-1.7B-Q4_K_M on CPU only (0.0 MiB VRAM always — fullscreen games & Tier 0..1 laptops).
- `--backend own_seed`: modular provider slot for owner-trained Skynet-Seed checkpoints (`seed_manifest.json`).
- Mandatory Win32 SYNCHRONIZE parent PID watchdog guarantees 0 orphan processes.
- Native llama.cpp abort callback + dedicated generation thread enables < 40 ms cancellation via `{"cmd":"cancel"}`.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import gc
import json
import os
from pathlib import Path
import re
import struct
import sys
import threading
import time

# Force strictly offline execution before ANY ML imports.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["ORT_DISABLE_TELEMETRY"] = "1"


def _preparse_backend(argv: list[str]) -> str:
    for i, tok in enumerate(argv):
        if tok == "--backend" and i + 1 < len(argv):
            return str(argv[i + 1]).strip().lower()
        if tok.startswith("--backend="):
            return tok.split("=", 1)[1].strip().lower()
    return "cuda_8b"


# CRITICAL: disable CUDA visibility BEFORE any DLL or llama_cpp import in cpu_1_7b mode.
_EARLY_BACKEND = _preparse_backend(sys.argv[1:])
if _EARLY_BACKEND == "cpu_1_7b":
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    os.environ["GGML_CUDA_DISABLE_GRAPHS"] = "1"


# CRITICAL: save original stdout FD for pure JSON-lines and route fd 1 -> stderr so native
# ggml/llama.cpp log prints never interleave with our JSON-lines protocol.
_JSON_OUT = sys.stdout
try:
    _dup_fd = os.dup(1)
    os.dup2(2, 1)
    _JSON_OUT = os.fdopen(_dup_fd, "w", encoding="utf-8", buffering=1)
except OSError:
    _JSON_OUT = sys.stdout


def _emit(lock: threading.Lock, payload: dict) -> None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    with lock:
        try:
            _JSON_OUT.write(line)
            _JSON_OUT.flush()
        except OSError:
            pass


def _start_parent_watchdog(parent_pid: int, on_parent_gone) -> None:
    if parent_pid <= 0:
        return

    def _watch() -> None:
        if os.name == "nt":
            try:
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
                k32.OpenProcess.restype = wintypes.HANDLE
                k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
                k32.WaitForSingleObject.restype = wintypes.DWORD
                k32.CloseHandle.argtypes = (wintypes.HANDLE,)
                k32.CloseHandle.restype = wintypes.BOOL
                handle = k32.OpenProcess(0x00100000, False, int(parent_pid))  # SYNCHRONIZE
                if not handle:
                    on_parent_gone()
                    return
                try:
                    while True:
                        rc = int(k32.WaitForSingleObject(handle, 500))
                        if rc == 0:
                            on_parent_gone()
                            return
                finally:
                    k32.CloseHandle(handle)
            except Exception:
                return
        else:
            while True:
                time.sleep(0.5)
                try:
                    os.kill(parent_pid, 0)
                except OSError:
                    on_parent_gone()
                    return

    t = threading.Thread(target=_watch, name="core-parent-watch", daemon=True)
    t.start()


def _register_cuda_dll_dirs(manifest: dict) -> None:
    """Register local CUDA 12.x DLL directories (strictly for GPU backends only)."""
    dirs: list[Path] = []
    sp = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if sp.is_dir():
        for d in sorted(sp.rglob("bin")):
            if d.is_dir():
                dirs.append(d)
    for raw_extra in (manifest.get("cuda_dll_dirs") or ()):
        try:
            p = Path(str(raw_extra))
            if p.is_dir() and p not in dirs:
                dirs.append(p)
        except Exception:
            pass
    local_nv = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\local\NVIDIA")
    if local_nv.is_dir():
        for d in sorted(local_nv.rglob("bin")):
            if d.is_dir() and d not in dirs:
                dirs.append(d)
    extra: list[str] = []
    for d in dirs:
        s = str(d)
        try:
            os.add_dll_directory(s)
        except Exception:
            pass
        extra.append(s)
    if extra:
        os.environ["PATH"] = os.pathsep.join(extra) + os.pathsep + os.environ.get("PATH", "")


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _LUID(ctypes.Structure):
    _fields_ = [
        ("LowPart", wintypes.DWORD),
        ("HighPart", wintypes.LONG),
    ]


class _DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [
        ("Description", ctypes.c_wchar * 128),
        ("VendorId", ctypes.c_uint),
        ("DeviceId", ctypes.c_uint),
        ("SubSysId", ctypes.c_uint),
        ("Revision", ctypes.c_uint),
        ("DedicatedVideoMemory", ctypes.c_size_t),
        ("DedicatedSystemMemory", ctypes.c_size_t),
        ("SharedSystemMemory", ctypes.c_size_t),
        ("AdapterLuid", _LUID),
        ("Flags", ctypes.c_uint),
    ]


class _DXGI_QUERY_VIDEO_MEMORY_INFO(ctypes.Structure):
    _fields_ = [
        ("Budget", ctypes.c_uint64),
        ("CurrentUsage", ctypes.c_uint64),
        ("AvailableForReservation", ctypes.c_uint64),
        ("CurrentReservation", ctypes.c_uint64),
    ]


_IID_IDXGIFactory1 = _GUID(
    0x770AAE78,
    0xF26F,
    0x4DBA,
    (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87),
)
_IID_IDXGIAdapter3 = _GUID(
    0x645967A4,
    0x1392,
    0x4310,
    (ctypes.c_ubyte * 8)(0xA7, 0x98, 0x80, 0x53, 0xCE, 0x3E, 0x93, 0xFD),
)

if os.name == "nt":
    _COM_QUERY_INTERFACE = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
    )
    _COM_RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _DXGI_ENUM_ADAPTERS1 = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)
    )
    _DXGI_GET_DESC1 = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_DXGI_ADAPTER_DESC1)
    )
    _DXGI_QUERY_VMEM = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.POINTER(_DXGI_QUERY_VIDEO_MEMORY_INFO)
    )
else:
    _COM_QUERY_INTERFACE = _COM_RELEASE = _DXGI_ENUM_ADAPTERS1 = _DXGI_GET_DESC1 = _DXGI_QUERY_VMEM = None


def _com_vtable_fn(ptr_val: int, vtable_index: int, proto):
    vtbl = ctypes.cast(ptr_val, ctypes.POINTER(ctypes.c_void_p)).contents.value
    if not vtbl:
        raise OSError("null COM vtable")
    fn_ptr = ctypes.cast(vtbl, ctypes.POINTER(ctypes.c_void_p))[vtable_index]
    if not fn_ptr:
        raise OSError("null COM method")
    return proto(fn_ptr)


def _com_release(ptr_val: int) -> None:
    if not ptr_val or _COM_RELEASE is None:
        return
    try:
        _com_vtable_fn(ptr_val, 2, _COM_RELEASE)(ptr_val)
    except Exception:
        pass


def _query_dxgi_own_vram_mib() -> float | None:
    """Query this process's exact local GPU VRAM (MiB) via DXGI 1.4 IDXGIAdapter3::QueryVideoMemoryInfo."""
    if os.name != "nt" or _DXGI_QUERY_VMEM is None:
        return None
    try:
        dxgi = ctypes.WinDLL("dxgi")
        dxgi.CreateDXGIFactory1.argtypes = (ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
        dxgi.CreateDXGIFactory1.restype = ctypes.c_long
    except Exception:
        return None

    factory_ptr = ctypes.c_void_p(0)
    try:
        hr = int(dxgi.CreateDXGIFactory1(ctypes.byref(_IID_IDXGIFactory1), ctypes.byref(factory_ptr)))
    except Exception:
        return None
    if hr < 0 or not factory_ptr.value:
        return None

    best_key: tuple[int, int, int] = (-1, -1, -1)
    best_usage_b: int | None = None
    max_plausible = 256 * 1024 * 1024 * 1024
    try:
        enum_fn = _com_vtable_fn(int(factory_ptr.value), 12, _DXGI_ENUM_ADAPTERS1)
        idx = 0
        while idx < 32:
            ad_ptr = ctypes.c_void_p(0)
            eh = int(enum_fn(int(factory_ptr.value), idx, ctypes.byref(ad_ptr)))
            if eh < 0 or not ad_ptr.value:
                break
            ptr_i = int(ad_ptr.value)
            ad3_ptr = ctypes.c_void_p(0)
            try:
                desc = _DXGI_ADAPTER_DESC1()
                gd_fn = _com_vtable_fn(ptr_i, 10, _DXGI_GET_DESC1)
                if int(gd_fn(ptr_i, ctypes.byref(desc))) >= 0:
                    flags = int(desc.Flags)
                    vendor_id = int(desc.VendorId)
                    if (flags & 2) == 0 and vendor_id != 0x1414:
                        qi_fn = _com_vtable_fn(ptr_i, 0, _COM_QUERY_INTERFACE)
                        if int(qi_fn(ptr_i, ctypes.byref(_IID_IDXGIAdapter3), ctypes.byref(ad3_ptr))) >= 0 and ad3_ptr.value:
                            info = _DXGI_QUERY_VIDEO_MEMORY_INFO()
                            q_fn = _com_vtable_fn(int(ad3_ptr.value), 14, _DXGI_QUERY_VMEM)
                            if int(q_fn(int(ad3_ptr.value), 0, 0, ctypes.byref(info))) >= 0:
                                cur_b = int(info.CurrentUsage)
                                if 0 <= cur_b < max_plausible:
                                    ded = max(0, int(desc.DedicatedVideoMemory))
                                    key = (1 if ded >= (1024 ** 3) else 0, 1 if cur_b > 0 else 0, ded)
                                    if key > best_key:
                                        best_key = key
                                        best_usage_b = cur_b
            except Exception:
                pass
            finally:
                if ad3_ptr.value:
                    _com_release(int(ad3_ptr.value))
                _com_release(ptr_i)
            idx += 1
    finally:
        _com_release(int(factory_ptr.value))

    if best_usage_b is None:
        return None
    return round(float(best_usage_b) / (1024.0 * 1024.0), 1)


_MAX_DELTA_VRAM_MIB_8B = 5600.0
_MAX_DELTA_VRAM_MIB_MOE = 11500.0
_RESIDUAL_THINK_RE = re.compile(r"(?is)<think>.*?(?:</think>|$)|</?think>")


def _read_gguf_block_count(model_path: Path, default_layers: int = 40) -> int:
    """Read `*.block_count` from GGUF v2/v3 header metadata in pure stdlib (< 1 ms, safe fallback)."""
    try:
        with model_path.open("rb") as fh:
            if fh.read(4) != b"GGUF":
                return default_layers
            ver_b = fh.read(4)
            if len(ver_b) < 4:
                return default_layers
            (version,) = struct.unpack("<I", ver_b)
            if version not in (2, 3):
                return default_layers
            hdr = fh.read(16)
            if len(hdr) < 16:
                return default_layers
            _n_tensors, n_kv = struct.unpack("<QQ", hdr)

            def _read_str() -> str:
                (slen,) = struct.unpack("<Q", fh.read(8))
                if slen > 65536:
                    raise ValueError("gguf_str_too_long")
                return fh.read(slen).decode("utf-8", errors="replace")

            scalar_sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}

            def _skip_val(vtype: int) -> None:
                if vtype in scalar_sizes:
                    fh.seek(scalar_sizes[vtype], os.SEEK_CUR)
                elif vtype == 8:
                    (slen,) = struct.unpack("<Q", fh.read(8))
                    fh.seek(slen, os.SEEK_CUR)
                elif vtype == 9:
                    elem_t, count = struct.unpack("<IQ", fh.read(12))
                    if elem_t in scalar_sizes:
                        fh.seek(scalar_sizes[elem_t] * count, os.SEEK_CUR)
                    else:
                        for _ in range(count):
                            _skip_val(elem_t)
                else:
                    raise ValueError(f"unknown_gguf_vtype:{vtype}")

            for _ in range(min(int(n_kv), 4096)):
                key = _read_str()
                (vtype,) = struct.unpack("<I", fh.read(4))
                if key.endswith(".block_count") and vtype in (4, 5, 10, 11):
                    fmt = "<I" if vtype == 4 else ("<i" if vtype == 5 else ("<Q" if vtype == 10 else "<q"))
                    (val,) = struct.unpack(fmt, fh.read(scalar_sizes[vtype]))
                    if 4 <= int(val) <= 256:
                        return int(val)
                else:
                    _skip_val(vtype)
    except Exception:
        pass
    return default_layers


def _plan_moe_35b_offload(
    model_path: Path,
    free_vram_bytes: int | None,
    n_ctx: int,
    *,
    default_layers: int = 40,
) -> tuple[bool, int, int]:
    """Compute `(cpu_moe, n_cpu_moe, total_layers)` for `Qwen3.6-35B-A3B` hybrid GPU CUDA + Zen4 DDR5 split.

    - If free VRAM at startup < 5.0 GiB -> `cpu_moe=True` (all MoE experts in DDR5, attention + Q8_0 KV on GPU ~2.2 GiB).
    - Otherwise target ~6.4..7.4 GiB VRAM on GPU (reserving >= 4.8 GiB free VRAM for simultaneous Whisper + ESpeech + WDDM)
      and place the remaining >= 5.4 GiB of inactive MoE experts in DDR5 RAM (`n_cpu_moe > 0` always).
    """
    total_layers = _read_gguf_block_count(model_path, default_layers=default_layers)
    free_gib = (
        float(free_vram_bytes) / float(1024 ** 3)
        if (free_vram_bytes is not None and free_vram_bytes > 0)
        else 11.5
    )
    if free_gib < 5.0:
        return (True, total_layers, total_layers)

    try:
        model_gib = float(model_path.stat().st_size) / float(1024 ** 3)
    except OSError:
        model_gib = 12.74

    usable_gib = min(7.2, max(2.4, free_gib - 4.8))
    kv_extra_gib = max(0.0, float(max(4096, int(n_ctx)) - 4096) / 16384.0) * 0.35
    base_gpu_gib = 2.35 + kv_extra_gib
    experts_total_gib = max(8.0, model_gib - 1.95)
    per_layer_gib = experts_total_gib / float(max(1, total_layers))

    min_cpu_moe_layers = max(1, int(round(5.4 / max(0.1, per_layer_gib))))
    max_gpu_moe_layers = max(0, total_layers - min_cpu_moe_layers)
    gpu_experts_budget_gib = max(0.0, usable_gib - base_gpu_gib)
    gpu_moe_layers = max(0, min(int(gpu_experts_budget_gib // max(0.05, per_layer_gib)), max_gpu_moe_layers))
    n_cpu_moe = total_layers - gpu_moe_layers
    if n_cpu_moe >= total_layers:
        return (True, total_layers, total_layers)
    return (False, int(n_cpu_moe), total_layers)


def _measure_own_vram_mib(
    *,
    mem_before: tuple[int, int] | None = None,
    max_delta_mib: float = _MAX_DELTA_VRAM_MIB_8B,
    fallback_mib: float = 4700.0,
) -> float:
    """Measure per-process VRAM in strict priority: 1) DXGI -> 2) NVML per-PID -> 3) clamped cudaMemGetInfo delta."""
    dxgi_mib = _query_dxgi_own_vram_mib()
    if dxgi_mib is not None and dxgi_mib > 16.0:
        return round(float(dxgi_mib), 1)
    nvml_mib = _query_nvml_own_vram_mib()
    if nvml_mib is not None and nvml_mib > 16.0:
        return round(float(nvml_mib), 1)
    mem_after = _query_cuda_free_total_bytes()
    if mem_before is not None and mem_after is not None:
        diff = mem_before[0] - mem_after[0]
        if diff > 64 * 1024 * 1024:
            delta_mib = float(diff) / (1024.0 * 1024.0)
            if delta_mib >= 128.0:
                return round(min(delta_mib, float(max_delta_mib)), 1)
    return round(min(float(fallback_mib), float(max_delta_mib)), 1)


def _query_nvml_own_vram_mib() -> float | None:
    """Query this process's exact dedicated GPU VRAM via nvml.dll (rejecting WDDM NVML_VALUE_NOT_AVAILABLE)."""
    if os.name != "nt":
        return None
    nvml = None
    for cand in (
        "nvml.dll",
        r"C:\Windows\System32\nvml.dll",
        r"C:\Program Files\NVIDIA Corporation\NVSMI\nvml.dll",
    ):
        try:
            nvml = ctypes.WinDLL(cand)
            break
        except OSError:
            continue
    if nvml is None:
        return None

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
            return None
        inited = True
        handle = ctypes.c_void_p()
        if int(nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle))) != 0:
            return None
        my_pid = os.getpid()
        max_plausible = 256 * 1024 * 1024 * 1024  # 256 GiB cap rejects 0xFFFFFFFFFFFFFFFF (NVML_VALUE_NOT_AVAILABLE)
        for fn_name in ("nvmlDeviceGetComputeRunningProcesses_v3", "nvmlDeviceGetGraphicsRunningProcesses_v3"):
            fn = getattr(nvml, fn_name, None)
            if fn is None:
                continue
            count = ctypes.c_uint(64)
            arr = (_NvmlProcInfo * 64)()
            rc = int(fn(handle, ctypes.byref(count), arr))
            if rc == 0:
                for i in range(min(int(count.value), 64)):
                    mem_b = int(arr[i].usedGpuMemory)
                    if int(arr[i].pid) == my_pid and 0 < mem_b < max_plausible:
                        return round(float(mem_b) / (1024.0 * 1024.0), 1)
        return None
    except Exception:
        return None
    finally:
        if inited:
            try:
                nvml.nvmlShutdown()
            except Exception:
                pass


def _query_nvml_free_total_bytes() -> tuple[int, int] | None:
    """Query free & total GPU VRAM bytes via `nvml.dll` without creating a CUDA context on the calling thread."""
    if os.name != "nt":
        return None
    nvml = None
    for cand in (
        "nvml.dll",
        r"C:\Windows\System32\nvml.dll",
        r"C:\Program Files\NVIDIA Corporation\NVSMI\nvml.dll",
    ):
        try:
            nvml = ctypes.WinDLL(cand)
            break
        except OSError:
            continue
    if nvml is None:
        return None

    class _NvmlMemory(ctypes.Structure):
        _fields_ = [
            ("total", ctypes.c_ulonglong),
            ("free", ctypes.c_ulonglong),
            ("used", ctypes.c_ulonglong),
        ]

    inited = False
    try:
        if int(nvml.nvmlInit_v2()) != 0:
            return None
        inited = True
        handle = ctypes.c_void_p()
        if int(nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle))) != 0:
            return None
        mem = _NvmlMemory()
        if int(nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(mem))) != 0:
            return None
        total_b = int(mem.total)
        free_b = int(mem.free)
        max_plausible = 256 * 1024 * 1024 * 1024
        if 0 < total_b < max_plausible and 0 <= free_b <= total_b:
            return (free_b, total_b)
        return None
    except Exception:
        return None
    finally:
        if inited:
            try:
                nvml.nvmlShutdown()
            except Exception:
                pass


def _query_cuda_free_total_bytes() -> tuple[int, int] | None:
    if os.name != "nt":
        return None
    nvml_mem = _query_nvml_free_total_bytes()
    if nvml_mem is not None:
        return nvml_mem
    for dll_name, fn_name in (("nvcuda.dll", "cuMemGetInfo_v2"), ("cudart64_12.dll", "cudaMemGetInfo")):
        try:
            lib = ctypes.WinDLL(dll_name)
            fn = getattr(lib, fn_name)
            fn.argtypes = (ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t))
            fn.restype = ctypes.c_int
            free_b = ctypes.c_size_t(0)
            total_b = ctypes.c_size_t(0)
            if int(fn(ctypes.byref(free_b), ctypes.byref(total_b))) == 0 and total_b.value > 0:
                return (int(free_b.value), int(total_b.value))
        except Exception:
            continue
    return None


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _query_process_working_set_mib() -> float | None:
    """Return current process RAM WorkingSet in MiB via Win32 GetProcessMemoryInfo."""
    if os.name != "nt":
        return None
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.argtypes = ()
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        proc_h = k32.GetCurrentProcess()
        pmc = _PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        ok = False
        try:
            fn = k32.K32GetProcessMemoryInfo
            fn.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESS_MEMORY_COUNTERS), wintypes.DWORD)
            fn.restype = wintypes.BOOL
            ok = bool(fn(proc_h, ctypes.byref(pmc), pmc.cb))
        except AttributeError:
            ok = False
        if not ok:
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            psapi.GetProcessMemoryInfo.argtypes = (
                wintypes.HANDLE,
                ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
                wintypes.DWORD,
            )
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            ok = bool(psapi.GetProcessMemoryInfo(proc_h, ctypes.byref(pmc), pmc.cb))
        if ok:
            return round(float(pmc.WorkingSetSize) / (1024.0 * 1024.0), 1)
    except Exception:
        pass
    return None


def _trim_process_working_set_win32() -> bool:
    """Flush duplicated GGUF mmap pages from process RAM WorkingSet after VRAM upload (0 disk I/O)."""
    try:
        gc.collect()
    except Exception:
        pass
    if os.name != "nt":
        return False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.argtypes = ()
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        proc_h = k32.GetCurrentProcess()
        trimmed = False
        try:
            fn = k32.K32EmptyWorkingSet
            fn.argtypes = (wintypes.HANDLE,)
            fn.restype = wintypes.BOOL
            trimmed = bool(fn(proc_h))
        except AttributeError:
            trimmed = False
        if not trimmed:
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            psapi.EmptyWorkingSet.argtypes = (wintypes.HANDLE,)
            psapi.EmptyWorkingSet.restype = wintypes.BOOL
            trimmed = bool(psapi.EmptyWorkingSet(proc_h))
        return bool(trimmed)
    except Exception:
        return False


def _load_manifest(manifest_path: Path | None) -> dict:
    if manifest_path is None:
        default = Path(__file__).resolve().with_name("engine_manifest.json")
        if default.is_file():
            manifest_path = default
    if manifest_path is not None and manifest_path.is_file():
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    return {}


def _build_qwen3_chatml_prompt(
    *,
    system_prompt: str,
    history: list[dict] | tuple[dict, ...],
    user_prompt: str,
    thinking: bool = False,
) -> str:
    """Build exact Qwen3 ChatML prompt with hard `/no_think` empty think-block when thinking=False."""
    parts: list[str] = []
    sys_txt = str(system_prompt or "").strip()
    if sys_txt:
        parts.append(f"<|im_start|>system\n{sys_txt}<|im_end|>\n")
    for turn in history or ():
        if not isinstance(turn, dict):
            continue
        role = str(turn.get("role") or "").strip().lower()
        content = str(turn.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            parts.append(f"<|im_start|>{role}\n{content}<|im_end|>\n")
    u_txt = str(user_prompt or "").strip()
    parts.append(f"<|im_start|>user\n{u_txt}<|im_end|>\n")
    if thinking:
        parts.append("<|im_start|>assistant\n<think>\n")
    else:
        parts.append("<|im_start|>assistant\n<think>\n\n</think>\n\n")
    return "".join(parts)


_ABORT_CB_TYPE = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p)


class _ThinkTagStreamFilter:
    """Streaming filter separating `<think>...</think>` reasoning from visible answer tokens."""

    def __init__(self, *, thinking_mode: bool) -> None:
        self.thinking_mode = bool(thinking_mode)
        self.in_think = bool(thinking_mode)
        self._buf = ""
        self._after_close_trim = bool(thinking_mode)

    def feed(self, piece: str) -> tuple[str, str]:
        """Return `(think_delta, visible_delta)` for an incoming token piece."""
        if not piece:
            return ("", "")
        self._buf += piece
        think_out: list[str] = []
        vis_out: list[str] = []

        while self._buf:
            if self.in_think:
                close_idx = self._buf.find("</think>")
                if close_idx >= 0:
                    before = self._buf[:close_idx]
                    if self.thinking_mode and before:
                        think_out.append(before)
                    self._buf = self._buf[close_idx + len("</think>") :]
                    self.in_think = False
                    self._after_close_trim = True
                    continue
                # Hold back potential partial "</think>" suffix
                keep = self._partial_tag_tail(self._buf, "</think>")
                emit_part = self._buf[: len(self._buf) - keep]
                if self.thinking_mode and emit_part:
                    think_out.append(emit_part)
                self._buf = self._buf[len(self._buf) - keep :]
                break
            else:
                if self._after_close_trim:
                    stripped = self._buf.lstrip("\r\n ")
                    if not stripped:
                        self._buf = ""
                        break
                    self._buf = stripped
                    self._after_close_trim = False
                open_idx = self._buf.find("<think>")
                stray_close = self._buf.find("</think>")
                if stray_close >= 0 and (open_idx < 0 or stray_close < open_idx):
                    if stray_close > 0:
                        vis_out.append(self._buf[:stray_close])
                    self._buf = self._buf[stray_close + len("</think>") :]
                    self._after_close_trim = True
                    continue
                if open_idx >= 0:
                    if open_idx > 0:
                        vis_out.append(self._buf[:open_idx])
                    self._buf = self._buf[open_idx + len("<think>") :]
                    self.in_think = True
                    continue
                keep = max(
                    self._partial_tag_tail(self._buf, "<think>"),
                    self._partial_tag_tail(self._buf, "</think>"),
                )
                emit_part = self._buf[: len(self._buf) - keep]
                if emit_part:
                    vis_out.append(emit_part)
                self._buf = self._buf[len(self._buf) - keep :]
                break

        return ("".join(think_out), "".join(vis_out))

    def flush(self) -> tuple[str, str]:
        rem = self._buf
        self._buf = ""
        if not rem:
            return ("", "")
        if self.in_think:
            return (rem if self.thinking_mode else "", "")
        return ("", rem)

    @staticmethod
    def _partial_tag_tail(buf: str, tag: str) -> int:
        max_k = min(len(buf), len(tag) - 1)
        for k in range(max_k, 0, -1):
            if buf.endswith(tag[:k]):
                return k
        return 0


class _LlamaCppEngine:
    """Wrapper over llama-cpp-python supporting GPU CUDA offload, pure CPU 0-VRAM, and < 40 ms abort."""

    def __init__(
        self,
        *,
        backend: str,
        model_path: Path,
        n_ctx: int,
        n_threads: int,
        manifest: dict,
        model_label: str,
    ) -> None:
        self.backend = backend
        self.model_path = model_path
        self.model_label = model_label
        self.n_ctx = int(n_ctx)
        self.use_gpu = backend in ("cuda_8b", "moe_35b")
        if backend == "own_seed":
            self.use_gpu = bool(manifest.get("own_seed_use_gpu", False))
        self.cpu_moe: bool = False
        self.n_cpu_moe: int = 0
        self.total_layers: int = 0
        self.max_delta_vram_mib: float = (
            _MAX_DELTA_VRAM_MIB_MOE if backend == "moe_35b" else _MAX_DELTA_VRAM_MIB_8B
        )

        if self.use_gpu:
            _register_cuda_dll_dirs(manifest)
        else:
            os.environ["CUDA_VISIBLE_DEVICES"] = ""

        lib_dir = Path(sys.prefix) / "Lib" / "site-packages" / "llama_cpp" / "lib"
        if lib_dir.is_dir():
            try:
                os.add_dll_directory(str(lib_dir))
            except Exception:
                pass
            os.environ["PATH"] = str(lib_dir) + os.pathsep + os.environ.get("PATH", "")

        import llama_cpp

        self._llama_cpp = llama_cpp

        # Explicitly load dynamic GGML backends:
        # - GPU mode: load all backends from llama_cpp/lib (includes ggml-cuda.dll + ggml-cpu-*.dll)
        # - CPU mode: load ONLY from cpu_backends_dir (ggml-cpu-*.dll, ZERO ggml-cuda.dll -> 0.0 MiB VRAM!)
        load_from_path = getattr(llama_cpp, "ggml_backend_load_all_from_path", None)
        if callable(load_from_path):
            if self.use_gpu and lib_dir.is_dir():
                load_from_path(str(lib_dir).encode("utf-8"))
            elif not self.use_gpu:
                cpu_dir_raw = str(manifest.get("cpu_backends_dir") or "").strip()
                cpu_dir = Path(cpu_dir_raw) if cpu_dir_raw else (Path(__file__).resolve().parent / "cpu_backends")
                if cpu_dir.is_dir():
                    load_from_path(str(cpu_dir).encode("utf-8"))
                elif lib_dir.is_dir():
                    load_from_path(str(lib_dir).encode("utf-8"))
        if hasattr(llama_cpp, "llama_backend_init"):
            llama_cpp.llama_backend_init()

        if self.use_gpu:
            if not bool(llama_cpp.llama_supports_gpu_offload()):
                raise RuntimeError("cuda_gpu_offload_unsupported")
            mem_before = _query_cuda_free_total_bytes()
        else:
            mem_before = None

        kwargs: dict = {
            "model_path": str(model_path),
            "n_gpu_layers": -1 if self.use_gpu else 0,
            "n_ctx": self.n_ctx,
            "n_batch": 512 if self.use_gpu else 256,
            "n_threads": max(1, int(n_threads)),
            "n_threads_batch": max(1, int(n_threads)),
            "offload_kqv": bool(self.use_gpu),
            "verbose": False,
        }
        self.kv_cache_quant = "f16"
        if self.use_gpu:
            kwargs["flash_attn_type"] = 1
            kwargs["type_k"] = 8  # GGML_TYPE_Q8_0 quantized KV cache (-~1.3 GB VRAM)
            kwargs["type_v"] = 8  # GGML_TYPE_Q8_0
            if backend == "moe_35b":
                ovr_n_cpu = int(manifest.get("moe_35b_n_cpu_moe") or 0)
                if ovr_n_cpu > 0:
                    self.total_layers = _read_gguf_block_count(model_path, default_layers=40)
                    self.cpu_moe = ovr_n_cpu >= self.total_layers
                    self.n_cpu_moe = min(ovr_n_cpu, self.total_layers)
                else:
                    self.cpu_moe, self.n_cpu_moe, self.total_layers = _plan_moe_35b_offload(
                        model_path,
                        mem_before[0] if mem_before is not None else None,
                        self.n_ctx,
                    )
                if self.cpu_moe:
                    kwargs["cpu_moe"] = True
                elif self.n_cpu_moe > 0:
                    kwargs["n_cpu_moe"] = int(self.n_cpu_moe)

        try:
            self.llm = llama_cpp.Llama(**kwargs)
            if self.use_gpu and kwargs.get("type_k") == 8 and kwargs.get("type_v") == 8:
                self.kv_cache_quant = "q8_0"
        except TypeError:
            kwargs.pop("type_k", None)
            kwargs.pop("type_v", None)
            try:
                self.llm = llama_cpp.Llama(**kwargs)
            except TypeError:
                kwargs.pop("flash_attn_type", None)
                self.llm = llama_cpp.Llama(**kwargs)

        # Flush duplicated GGUF mmap pages from RAM WorkingSet after GPU layers are uploaded to VRAM.
        self.ram_ws_before_mib: float | None = _query_process_working_set_mib()
        if self.use_gpu:
            _trim_process_working_set_win32()
        self.ram_ws_after_mib: float | None = _query_process_working_set_mib()

        # Keep native abort callback bound to a thread-safe cancel flag
        self._cancel_event = threading.Event()
        self._abort_cb_ref = _ABORT_CB_TYPE(lambda _data: bool(self._cancel_event.is_set()))
        self._bind_abort_callback()

        # Measure real per-process GPU VRAM footprint (DXGI -> NVML per-PID -> clamped cudaMemGetInfo delta)
        if self.use_gpu:
            fallback_vram = (2300.0 if self.cpu_moe else 7100.0) if backend == "moe_35b" else 4700.0
            self.vram_mib = _measure_own_vram_mib(
                mem_before=mem_before,
                max_delta_mib=self.max_delta_vram_mib,
                fallback_mib=fallback_vram,
            )
        else:
            self.vram_mib = 0.0

    def _bind_abort_callback(self) -> None:
        try:
            ctx_obj = getattr(self.llm, "_ctx", None)
            ctx_ptr = getattr(ctx_obj, "ctx", None)
            set_cb = getattr(self._llama_cpp, "llama_set_abort_callback", None)
            if ctx_ptr is not None and callable(set_cb):
                set_cb(ctx_ptr, self._abort_cb_ref, None)
        except Exception:
            pass

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def clear_cancel(self) -> None:
        self._cancel_event.clear()

    def refresh_vram_mib(self) -> float:
        if not self.use_gpu or self.llm is None:
            self.vram_mib = 0.0
            return 0.0
        dxgi_mib = _query_dxgi_own_vram_mib()
        if dxgi_mib is not None and dxgi_mib > 16.0:
            self.vram_mib = round(float(dxgi_mib), 1)
            return self.vram_mib
        nvml_mib = _query_nvml_own_vram_mib()
        if nvml_mib is not None and nvml_mib > 16.0:
            self.vram_mib = round(float(nvml_mib), 1)
            return self.vram_mib
        self.vram_mib = round(min(max(0.0, float(self.vram_mib)), self.max_delta_vram_mib), 1)
        return self.vram_mib

    def generate_stream(
        self,
        *,
        prompt_text: str,
        max_tokens: int,
        temperature: float,
        top_p: float,
        repeat_penalty: float,
        thinking: bool,
        on_delta,
        on_think_delta,
    ) -> dict:
        self.clear_cancel()
        t0 = time.perf_counter()
        first_vis_t: float | None = None
        first_any_t: float | None = None
        gen_tokens = 0
        vis_parts: list[str] = []
        think_parts: list[str] = []
        raw_pieces: list[str] = []
        filt = _ThinkTagStreamFilter(thinking_mode=thinking)

        eff_max = max(32 if thinking else 16, min(int(max_tokens), 8192))
        think_budget = max(64, min(int(eff_max * 0.60), 1400)) if thinking else eff_max
        temp_clamped = max(0.0, min(float(temperature), 1.5))
        top_p_clamped = max(0.1, min(float(top_p), 1.0))
        rep_clamped = max(1.0, min(float(repeat_penalty), 1.4))

        stop_seqs = ["<|im_end|>", "<|endoftext|>", "<|im_start|>"]
        stream = self.llm.create_completion(
            prompt=prompt_text,
            max_tokens=eff_max,
            temperature=temp_clamped,
            top_p=top_p_clamped,
            repeat_penalty=rep_clamped,
            stop=stop_seqs,
            stream=True,
        )

        cancelled = False
        try:
            for chunk in stream:
                if self._cancel_event.is_set():
                    cancelled = True
                    break
                choices = chunk.get("choices") if isinstance(chunk, dict) else None
                if not choices:
                    continue
                piece = str(choices[0].get("text") or "")
                if not piece:
                    continue
                raw_pieces.append(piece)
                gen_tokens += 1
                now_t = time.perf_counter()
                if first_any_t is None:
                    first_any_t = now_t
                t_delta, v_delta = filt.feed(piece)
                if t_delta:
                    think_parts.append(t_delta)
                    on_think_delta(t_delta)
                if v_delta:
                    if first_vis_t is None:
                        first_vis_t = now_t
                    vis_parts.append(v_delta)
                    on_delta(v_delta)
                if thinking and filt.in_think and gen_tokens >= think_budget:
                    break
        except Exception:
            if self._cancel_event.is_set():
                cancelled = True
            else:
                raise
        finally:
            try:
                stream.close()
            except Exception:
                pass

        still_in_think = bool(thinking and filt.in_think)
        if not cancelled:
            t_tail, v_tail = filt.flush()
            if t_tail:
                think_parts.append(t_tail)
                on_think_delta(t_tail)
            if v_tail:
                if first_vis_t is None:
                    first_vis_t = time.perf_counter()
                vis_parts.append(v_tail)
                on_delta(v_tail)

        # Two-phase thinking budget guard: if phase 1 exhausted `think_budget` (or `eff_max`) inside `<think>`
        # without producing visible answer text, force `</think>` closure on the warm prefix KV cache and stream answer.
        if (not cancelled) and thinking and (still_in_think or not "".join(vis_parts).strip()) and not "".join(vis_parts).strip():
            cont_prompt = prompt_text + "".join(raw_pieces).rstrip() + "\n</think>\n\n"
            vis_budget = max(160, eff_max - gen_tokens)
            filt2 = _ThinkTagStreamFilter(thinking_mode=False)
            stream2 = self.llm.create_completion(
                prompt=cont_prompt,
                max_tokens=vis_budget,
                temperature=temp_clamped,
                top_p=top_p_clamped,
                repeat_penalty=rep_clamped,
                stop=stop_seqs,
                stream=True,
            )
            try:
                for chunk in stream2:
                    if self._cancel_event.is_set():
                        cancelled = True
                        break
                    choices = chunk.get("choices") if isinstance(chunk, dict) else None
                    if not choices:
                        continue
                    piece = str(choices[0].get("text") or "")
                    if not piece:
                        continue
                    gen_tokens += 1
                    now_t = time.perf_counter()
                    if first_any_t is None:
                        first_any_t = now_t
                    _t2, v_delta2 = filt2.feed(piece)
                    if v_delta2:
                        if first_vis_t is None:
                            first_vis_t = now_t
                        vis_parts.append(v_delta2)
                        on_delta(v_delta2)
            except Exception:
                if self._cancel_event.is_set():
                    cancelled = True
                else:
                    raise
            finally:
                try:
                    stream2.close()
                except Exception:
                    pass
            if not cancelled:
                _t2_tail, v_tail2 = filt2.flush()
                if v_tail2:
                    if first_vis_t is None:
                        first_vis_t = time.perf_counter()
                    vis_parts.append(v_tail2)
                    on_delta(v_tail2)

        elapsed_s = max(1e-4, time.perf_counter() - t0)
        ttft_ms = round(((first_vis_t or first_any_t or time.perf_counter()) - t0) * 1000.0, 1)
        gen_s = max(1e-4, time.perf_counter() - (first_any_t or t0))
        tok_per_sec = round(float(gen_tokens) / gen_s, 1) if gen_tokens >= 2 else round(float(gen_tokens) / elapsed_s, 1)

        clean_vis = _RESIDUAL_THINK_RE.sub("", "".join(vis_parts)).strip()
        return {
            "cancelled": cancelled,
            "text": clean_vis,
            "thinking": "".join(think_parts).strip(),
            "tokens": gen_tokens,
            "ttft_ms": ttft_ms,
            "elapsed_ms": round(elapsed_s * 1000.0, 1),
            "tok_per_sec": tok_per_sec,
            "vram_mib": self.refresh_vram_mib(),
        }

    def close(self) -> None:
        self.request_cancel()
        try:
            if hasattr(self.llm, "close"):
                self.llm.close()
        except Exception:
            pass
        self.llm = None
        self.vram_mib = 0.0


def _resolve_model_spec(backend: str, manifest: dict, model_override: str) -> tuple[Path, str, int]:
    if model_override:
        p = Path(model_override)
        return (p, p.stem, 4096)
    if backend == "cuda_8b":
        raw = str(manifest.get("qwen3_8b_model_path") or "").strip()
        if not raw:
            raise FileNotFoundError("qwen3_8b_model_path_missing")
        n_ctx = int(manifest.get("cuda_8b_n_ctx") or 4096)
        return (Path(raw), "Qwen3-8B", n_ctx)
    if backend == "moe_35b":
        raw = str(manifest.get("qwen36_35b_moe_model_path") or "").strip()
        if not raw:
            raise FileNotFoundError("qwen36_35b_moe_model_path_missing")
        n_ctx = int(manifest.get("moe_35b_n_ctx") or 4096)
        return (Path(raw), "Qwen3.6-35B-A3B", n_ctx)
    if backend == "cpu_1_7b":
        raw = str(manifest.get("qwen3_1_7b_model_path") or "").strip()
        if not raw:
            raise FileNotFoundError("qwen3_1_7b_model_path_missing")
        n_ctx = int(manifest.get("cpu_1_7b_n_ctx") or 4096)
        return (Path(raw), "Qwen3-1.7B", n_ctx)
    raise ValueError(f"unsupported_backend: {backend}")


def main() -> int:
    parser = argparse.ArgumentParser(description="SkynetVS Cognitive Core v2 offline sidecar daemon")
    parser.add_argument("--backend", choices=("cuda_8b", "moe_35b", "cpu_1_7b", "own_seed"), default="cuda_8b")
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--model-path", type=str, default="")
    parser.add_argument("--model-label", type=str, default="")
    parser.add_argument("--parent-pid", type=int, default=0)
    parser.add_argument("--idle-exit-sec", type=float, default=1200.0)
    parser.add_argument("--n-ctx", type=int, default=0)
    parser.add_argument("--n-threads", type=int, default=0)
    args = parser.parse_args()

    out_lock = threading.Lock()
    stop_all = threading.Event()
    engine_lock = threading.Lock()
    state_lock = threading.Lock()
    active_req_id = [""]
    active_worker_thread: list[threading.Thread | None] = [None]

    def _on_parent_gone() -> None:
        stop_all.set()
        os._exit(0)

    _start_parent_watchdog(int(args.parent_pid), _on_parent_gone)

    manifest = _load_manifest(args.manifest)
    backend_name = str(args.backend).strip().lower()
    idle_exit_sec = max(0.0, float(args.idle_exit_sec))
    idle_exit_box = [idle_exit_sec]
    last_activity = [time.monotonic()]
    busy_flag = [False]

    cpu_count = max(1, int(os.cpu_count() or 4))
    if backend_name == "moe_35b":
        default_threads = min(8, cpu_count)
    elif backend_name == "cpu_1_7b":
        default_threads = max(2, min(8, cpu_count // 2))
    else:
        default_threads = min(6, cpu_count)
    n_threads = int(args.n_threads) if int(args.n_threads) > 0 else default_threads

    t_load0 = time.perf_counter()
    try:
        model_path, default_label, default_ctx = _resolve_model_spec(backend_name, manifest, args.model_path)
        if not model_path.is_file():
            raise FileNotFoundError(f"model_not_found: {model_path}")
        with model_path.open("rb") as fh:
            if fh.read(4) != b"GGUF":
                raise ValueError(f"invalid_gguf_header: {model_path.name}")
        n_ctx = int(args.n_ctx) if int(args.n_ctx) > 0 else default_ctx
        model_label = str(args.model_label or default_label).strip() or default_label
        engine = _LlamaCppEngine(
            backend=backend_name,
            model_path=model_path,
            n_ctx=n_ctx,
            n_threads=n_threads,
            manifest=manifest,
            model_label=model_label,
        )
        device_label = "cuda" if engine.use_gpu else "cpu"
    except Exception as exc:
        _emit(
            out_lock,
            {
                "event": "fatal",
                "backend": backend_name,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )
        return 2

    load_ms = round((time.perf_counter() - t_load0) * 1000.0, 1)

    def _idle_watcher() -> None:
        if backend_name not in ("cuda_8b", "moe_35b", "cpu_1_7b"):
            return
        while not stop_all.is_set():
            time.sleep(1.0)
            with state_lock:
                limit_s = idle_exit_box[0]
                is_busy = busy_flag[0]
                idle_for = time.monotonic() - last_activity[0]
            if limit_s > 0.0 and (not is_busy) and idle_for >= limit_s:
                if engine_lock.acquire(blocking=False):
                    try:
                        with state_lock:
                            if busy_flag[0] or (time.monotonic() - last_activity[0]) < idle_exit_box[0]:
                                continue
                        stop_all.set()
                        engine.close()
                        _emit(
                            out_lock,
                            {
                                "event": "parked",
                                "id": "",
                                "backend": backend_name,
                                "reason": "idle_timeout",
                                "vram_mib": 0.0,
                            },
                        )
                        os._exit(0)
                    finally:
                        engine_lock.release()

    threading.Thread(target=_idle_watcher, name="core-idle-watch", daemon=True).start()

    _emit(
        out_lock,
        {
            "event": "ready",
            "backend": backend_name,
            "device": device_label,
            "model_name": engine.model_label,
            "n_ctx": engine.n_ctx,
            "n_cpu_moe": engine.n_cpu_moe,
            "cpu_moe": engine.cpu_moe,
            "kv_cache_quant": engine.kv_cache_quant,
            "pid": os.getpid(),
            "load_ms": load_ms,
            "idle_exit_sec": idle_exit_sec,
            "vram_mib": engine.vram_mib,
            "ram_ws_before_mib": engine.ram_ws_before_mib,
            "ram_ws_after_mib": engine.ram_ws_after_mib,
        },
    )

    def _run_generation(req_id: str, req: dict) -> None:
        try:
            with engine_lock:
                system_prompt = str(req.get("system_prompt") or "")
                user_prompt = str(req.get("prompt") or "")
                history = req.get("history") if isinstance(req.get("history"), list) else []
                thinking = bool(req.get("thinking", False))
                max_tokens = int(req.get("max_tokens") or (160 if str(req.get("mode") or "") == "voice" else (2048 if thinking else 1024)))
                temperature = float(req.get("temperature", 0.55 if thinking else 0.45))
                top_p = float(req.get("top_p", 0.9))
                repeat_penalty = float(req.get("repeat_penalty", 1.08))

                prompt_text = _build_qwen3_chatml_prompt(
                    system_prompt=system_prompt,
                    history=history,
                    user_prompt=user_prompt,
                    thinking=thinking,
                )

                res = engine.generate_stream(
                    prompt_text=prompt_text,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=top_p,
                    repeat_penalty=repeat_penalty,
                    thinking=thinking,
                    on_delta=lambda txt: _emit(out_lock, {"event": "delta", "id": req_id, "text": txt}),
                    on_think_delta=lambda txt: _emit(out_lock, {"event": "think_delta", "id": req_id, "text": txt}),
                )

                if res["cancelled"]:
                    _emit(
                        out_lock,
                        {
                            "event": "cancelled",
                            "id": req_id,
                            "backend": backend_name,
                            "model_name": engine.model_label,
                            "text": res["text"],
                            "thinking": res["thinking"],
                            "tokens": res["tokens"],
                            "elapsed_ms": res["elapsed_ms"],
                            "vram_mib": res["vram_mib"],
                        },
                    )
                else:
                    _emit(
                        out_lock,
                        {
                            "event": "done",
                            "id": req_id,
                            "backend": backend_name,
                            "model_name": engine.model_label,
                            "text": res["text"],
                            "thinking": res["thinking"],
                            "tokens": res["tokens"],
                            "ttft_ms": res["ttft_ms"],
                            "elapsed_ms": res["elapsed_ms"],
                            "tok_per_sec": res["tok_per_sec"],
                            "vram_mib": res["vram_mib"],
                        },
                    )
        except Exception as exc:
            _emit(
                out_lock,
                {
                    "event": "error",
                    "id": req_id,
                    "backend": backend_name,
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )
        finally:
            with state_lock:
                busy_flag[0] = False
                if active_req_id[0] == req_id:
                    active_req_id[0] = ""
                last_activity[0] = time.monotonic()

    # Reconfigure stdin to UTF-8 because SkynetVSEngine.exe passes `-I` (ignoring PYTHONIOENCODING on CP1251 Windows)
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    try:
        for raw_bytes in sys.stdin.buffer:
            if stop_all.is_set():
                break
            line = raw_bytes.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                _emit(out_lock, {"event": "error", "id": "", "error": f"invalid_json: {exc}"})
                continue
            if not isinstance(req, dict):
                continue

            cmd = str(req.get("cmd") or "").strip().lower()
            req_id = str(req.get("id") or "")

            if cmd == "ping":
                _emit(
                    out_lock,
                    {
                        "event": "pong",
                        "id": req_id,
                        "backend": backend_name,
                        "device": device_label,
                        "model_name": engine.model_label,
                        "pid": os.getpid(),
                        "vram_mib": engine.refresh_vram_mib(),
                    },
                )
            elif cmd == "status":
                with state_lock:
                    idle_now = round(max(0.0, time.monotonic() - last_activity[0]), 2)
                    cur_limit = idle_exit_box[0]
                    is_busy = busy_flag[0]
                _emit(
                    out_lock,
                    {
                        "event": "status",
                        "id": req_id,
                        "backend": backend_name,
                        "device": device_label,
                        "model_name": engine.model_label,
                        "n_ctx": engine.n_ctx,
                        "n_cpu_moe": engine.n_cpu_moe,
                        "cpu_moe": engine.cpu_moe,
                        "pid": os.getpid(),
                        "busy": is_busy,
                        "idle_sec": idle_now,
                        "idle_exit_sec": cur_limit,
                        "vram_mib": engine.refresh_vram_mib(),
                        "ram_ws_mib": _query_process_working_set_mib(),
                    },
                )
            elif cmd == "set_idle_sec":
                try:
                    new_sec = max(0.0, float(req.get("idle_sec")))
                except (TypeError, ValueError):
                    _emit(out_lock, {"event": "error", "id": req_id, "error": "invalid_idle_sec"})
                    continue
                with state_lock:
                    idle_exit_box[0] = new_sec
                _emit(
                    out_lock,
                    {
                        "event": "idle_updated",
                        "id": req_id,
                        "backend": backend_name,
                        "idle_sec": new_sec,
                    },
                )
            elif cmd == "cancel":
                target_id = str(req.get("req_id") or req_id or "").strip()
                with state_lock:
                    cur_id = active_req_id[0]
                    should_cancel = (not target_id) or (target_id == cur_id)
                if should_cancel:
                    engine.request_cancel()
                _emit(
                    out_lock,
                    {
                        "event": "cancel_ack",
                        "id": req_id,
                        "req_id": target_id or cur_id,
                    },
                )
            elif cmd == "generate":
                prev_t = active_worker_thread[0]
                if prev_t is not None and prev_t.is_alive():
                    engine.request_cancel()
                    prev_t.join(timeout=1.5)
                with state_lock:
                    busy_flag[0] = True
                    active_req_id[0] = req_id
                    last_activity[0] = time.monotonic()
                worker = threading.Thread(
                    target=_run_generation,
                    args=(req_id, req),
                    name=f"core-gen-{req_id[:8]}",
                    daemon=True,
                )
                active_worker_thread[0] = worker
                worker.start()
            elif cmd == "park":
                stop_all.set()
                engine.request_cancel()
                wt = active_worker_thread[0]
                if wt is not None and wt.is_alive():
                    wt.join(timeout=1.5)
                with engine_lock:
                    engine.close()
                    _emit(
                        out_lock,
                        {
                            "event": "parked",
                            "id": req_id,
                            "backend": backend_name,
                            "vram_mib": 0.0,
                        },
                    )
                return 0
            elif cmd == "shutdown":
                stop_all.set()
                engine.request_cancel()
                wt = active_worker_thread[0]
                if wt is not None and wt.is_alive():
                    wt.join(timeout=1.5)
                with engine_lock:
                    engine.close()
                    _emit(
                        out_lock,
                        {
                            "event": "bye",
                            "id": req_id,
                            "backend": backend_name,
                            "vram_mib": 0.0,
                        },
                    )
                return 0
            else:
                _emit(out_lock, {"event": "error", "id": req_id, "error": f"unknown_cmd: {cmd}"})
    finally:
        stop_all.set()
        engine.request_cancel()
        wt = active_worker_thread[0]
        if wt is not None and wt.is_alive():
            wt.join(timeout=1.0)
        try:
            engine.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
