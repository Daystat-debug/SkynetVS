"""Headless local neural TTS sidecar daemon for ESpeech-Skynet v2_3.

Protocol: stdin/stdout JSON-lines (UTF-8), zero TCP ports, zero console windows.
- Streams 24000 Hz mono int16 PCM sentence-by-sentence (`chunk` events) for minimum TTFA.
- Supports immediate mid-utterance `cancel` (for voice interruption "Скайнет, замолчи").
- Auto-parks CUDA weights to CPU RAM (`0.0 MiB` allocated & reserved VRAM) after 1200 s (20 min) idle
  or immediately upon `"park"` / `park_after=true` (gaming mode protection).
- Automatically exits with 0 orphan processes on stdin EOF or parent PID termination.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
from ctypes import wintypes
import gc
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time

# Force strictly offline local execution before any HF/torch import
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"


def _emit(lock: threading.Lock, payload: dict) -> None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    with lock:
        try:
            sys.stdout.write(line)
            sys.stdout.flush()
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
                        if rc == 0:  # WAIT_OBJECT_0 -> parent exited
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

    t = threading.Thread(target=_watch, name="espeech-parent-watch", daemon=True)
    t.start()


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

_MAX_DELTA_VRAM_MIB_ESPEECH = 1500.0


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


def _query_nvml_own_vram_mib() -> float | None:
    """Query this process's dedicated GPU VRAM via nvml.dll (rejecting WDDM NVML_VALUE_NOT_AVAILABLE)."""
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
        max_plausible = 256 * 1024 * 1024 * 1024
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


def _query_cuda_free_total_bytes() -> tuple[int, int] | None:
    if os.name != "nt":
        return None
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


def refresh_vram_mib(
    engine,
    *,
    mem_before: tuple[int, int] | None = None,
    max_delta_mib: float = _MAX_DELTA_VRAM_MIB_ESPEECH,
) -> float:
    """Measure per-process ESpeech GPU VRAM: 1) DXGI -> 2) NVML per-PID -> 3) clamped torch/cudaMemGetInfo delta."""
    if engine is None or (not bool(getattr(engine, "use_cuda", False))) or bool(getattr(engine, "is_parked", False)):
        return 0.0
    dxgi_mib = _query_dxgi_own_vram_mib()
    if dxgi_mib is not None and dxgi_mib > 16.0:
        return round(float(dxgi_mib), 1)
    nvml_mib = _query_nvml_own_vram_mib()
    if nvml_mib is not None and nvml_mib > 16.0:
        return round(float(nvml_mib), 1)
    try:
        st = engine.vram_stats() if hasattr(engine, "vram_stats") else {}
        if isinstance(st, dict):
            resv_m = float(st.get("reserved_mib") or 0.0)
            alloc_m = float(st.get("allocated_mib") or 0.0)
            torch_m = max(resv_m, alloc_m)
            if torch_m > 16.0:
                return round(min(torch_m, float(max_delta_mib)), 1)
    except Exception:
        pass
    mem_after = _query_cuda_free_total_bytes()
    if mem_before is not None and mem_after is not None:
        diff = mem_before[0] - mem_after[0]
        if diff > 32 * 1024 * 1024:
            delta_mib = float(diff) / (1024.0 * 1024.0)
            return round(min(delta_mib, float(max_delta_mib)), 1)
    return 0.0


def _vram_payload(engine, *, mem_before: tuple[int, int] | None = None, parked_override: bool = False) -> tuple[dict, float]:
    stats = dict(engine.vram_stats()) if (engine is not None and hasattr(engine, "vram_stats")) else {}
    if parked_override or engine is None or (not bool(getattr(engine, "use_cuda", False))) or bool(getattr(engine, "is_parked", False)):
        stats["process_vram_mib"] = 0.0
        return (stats, 0.0)
    mib = refresh_vram_mib(engine, mem_before=mem_before)
    stats["process_vram_mib"] = mib
    return (stats, mib)


def _load_manifest(manifest_path: Path | None) -> dict:
    if manifest_path is None:
        default = Path(__file__).resolve().with_name("engine_manifest.json")
        if default.is_file():
            manifest_path = default
    if manifest_path is not None and manifest_path.is_file():
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    return {}


def _build_engine(manifest: dict, *, device: str, nfe_step: int, start_parked: bool):
    # Ensure voice-engine-v23 directory is first on sys.path for local copies of engine modules
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    if manifest.get("hf_cache_dir"):
        os.environ["HF_HOME"] = str(manifest["hf_cache_dir"])

    from espeech_prod_engine import EngineConfig, SkynetESpeechEngine

    cfg_kwargs: dict = {
        "device": device,
        "gpu_dtype": str(manifest.get("gpu_dtype") or "fp16"),
        "nfe_step": int(nfe_step),
        "speed": float(manifest.get("base_speed") or 1.08),
    }
    path_map = (
        ("checkpoint", "ckpt_path"),
        ("question_checkpoint", "question_ckpt_path"),
        ("ref_wav", "ref_wav_path"),
        ("vocab", "vocab_path"),
        ("vocos_dir", "vocos_dir"),
        ("ruaccent_dir", "ruaccent_dir"),
        ("ltas_fir", "ltas_fir_path"),
    )
    for m_key, cfg_key in path_map:
        val = manifest.get(m_key)
        if val:
            cfg_kwargs[cfg_key] = Path(str(val))
    ref_text_val = manifest.get("ref_text")
    if ref_text_val:
        cfg_kwargs["ref_text"] = str(ref_text_val)

    cfg = EngineConfig(**cfg_kwargs)
    engine = SkynetESpeechEngine(cfg)
    if start_parked and engine.use_cuda:
        engine.park_to_ram()
    return engine


def _trim_working_set() -> None:
    try:
        gc.collect()
    except Exception:
        pass
    if os.name != "nt":
        return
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
            psapi.EmptyWorkingSet(proc_h)
    except Exception:
        pass


def _float32_to_pcm16_bytes(audio) -> bytes:
    import numpy as np

    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return b""
    clipped = np.clip(arr, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def main() -> int:
    parser = argparse.ArgumentParser(description="ESpeech-Skynet v2_3 headless JSON-lines TTS daemon")
    parser.add_argument("--manifest", type=Path, default=None, help="Path to engine_manifest.json")
    parser.add_argument("--parent-pid", type=int, default=0, help="Parent PID to auto-exit on death")
    parser.add_argument("--idle-park-sec", type=float, default=1200.0, help="Seconds idle before auto-parking VRAM")
    parser.add_argument("--device", type=str, default="cuda", help="cuda or cpu")
    parser.add_argument("--nfe-step", type=int, default=None, help="Diffusion NFE steps (default from manifest or 16)")
    parser.add_argument("--start-parked", action="store_true", help="Park to CPU RAM right after load")
    parser.add_argument(
        "--defer-warmup",
        action="store_true",
        help="Skip eager warmup() and startup working-set trim before ready (for on-demand live synth)",
    )
    parser.add_argument(
        "--bg-warmup",
        action="store_true",
        help="Emit ready right after load and run fast warmup() in worker if queue stays empty",
    )
    args = parser.parse_args()

    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    out_lock = threading.Lock()
    stop_all = threading.Event()

    def _force_exit_on_orphan() -> None:
        stop_all.set()
        time.sleep(0.05)
        os._exit(0)

    _start_parent_watchdog(args.parent_pid, _force_exit_on_orphan)

    t0 = time.perf_counter()
    warmup_ms = 0.0
    defer_warmup = bool(args.defer_warmup)
    bg_warmup = bool(args.bg_warmup) and (not defer_warmup) and (not bool(args.start_parked))
    mem_before = _query_cuda_free_total_bytes() if str(args.device).startswith("cuda") else None
    try:
        manifest = _load_manifest(args.manifest)
        eff_nfe = int(args.nfe_step) if args.nfe_step is not None else int(manifest.get("nfe_step") or 16)
        engine = _build_engine(
            manifest,
            device=args.device,
            nfe_step=eff_nfe,
            start_parked=bool(args.start_parked),
        )
        if not args.start_parked and not defer_warmup and not bg_warmup:
            try:
                warmup_ms = round(float(engine.warmup(fast=True)), 2)
            except TypeError:
                warmup_ms = round(float(engine.warmup()), 2)
        if args.start_parked:
            _trim_working_set()
    except Exception as exc:
        _emit(out_lock, {"event": "fatal", "error": f"{type(exc).__name__}: {exc}"})
        return 2

    load_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    engine_lock = threading.Lock()
    work_queue: queue.Queue = queue.Queue()
    state_lock = threading.Lock()
    active_req_id: list[str | None] = [None]
    active_cancel = threading.Event()
    cancelled_ids: set[str] = set()
    last_activity = [time.monotonic()]
    synth_busy = [False]
    idle_park_box = [max(0.0, float(args.idle_park_sec))]
    cpu_auto_parked = [bool(args.start_parked) and (not bool(engine.use_cuda))]

    def _idle_parker() -> None:
        while not stop_all.wait(0.25):
            if not work_queue.empty():
                continue
            with state_lock:
                busy = synth_busy[0]
                idle_s = idle_park_box[0]
                idle_elapsed = time.monotonic() - last_activity[0]
                cpu_parked = cpu_auto_parked[0]
            if (
                idle_s <= 0.0
                or busy
                or engine.is_parked
                or (not engine.use_cuda and cpu_parked)
                or idle_elapsed < idle_s
                or not work_queue.empty()
            ):
                continue
            if engine_lock.acquire(blocking=False):
                try:
                    if engine.is_parked or not work_queue.empty():
                        continue
                    with state_lock:
                        idle_s = idle_park_box[0]
                        if (
                            idle_s <= 0.0
                            or synth_busy[0]
                            or (not engine.use_cuda and cpu_auto_parked[0])
                            or (time.monotonic() - last_activity[0]) < idle_s
                            or not work_queue.empty()
                        ):
                            continue
                    stats = engine.park_to_ram() if engine.use_cuda else engine.vram_stats()
                    if not engine.use_cuda:
                        with state_lock:
                            cpu_auto_parked[0] = True
                    _trim_working_set()
                    with state_lock:
                        last_activity[0] = time.monotonic()
                    if isinstance(stats, dict):
                        stats = dict(stats)
                        stats["process_vram_mib"] = 0.0
                    _emit(out_lock, {"event": "auto_parked", "parked": True, "vram": stats, "vram_mib": 0.0})
                except Exception:
                    pass
                finally:
                    engine_lock.release()

    def _worker_main() -> None:
        while not stop_all.is_set():
            try:
                item = work_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                return
            cmd = item.get("cmd")
            req_id = str(item.get("id") or "")

            if cmd == "_bg_warmup":
                if not work_queue.empty() or stop_all.is_set():
                    continue
                with engine_lock:
                    if not work_queue.empty() or stop_all.is_set() or engine.is_parked:
                        continue
                    try:
                        bg_w_ms = round(float(engine.warmup(fast=True)), 2)
                    except TypeError:
                        bg_w_ms = round(float(engine.warmup()), 2)
                    except Exception:
                        bg_w_ms = 0.0
                with state_lock:
                    last_activity[0] = time.monotonic()
                v_dict, v_mib = _vram_payload(engine, mem_before=mem_before)
                _emit(out_lock, {"event": "bg_warmed", "warmup_ms": bg_w_ms, "vram": v_dict, "vram_mib": v_mib})
                continue

            if cmd == "park":
                with engine_lock:
                    stats = engine.park_to_ram() if engine.use_cuda else engine.vram_stats()
                    _trim_working_set()
                with state_lock:
                    last_activity[0] = time.monotonic()
                if isinstance(stats, dict):
                    stats = dict(stats)
                    stats["process_vram_mib"] = 0.0
                _emit(out_lock, {"event": "parked", "id": req_id, "parked": engine.is_parked, "vram": stats, "vram_mib": 0.0})
                continue

            if cmd == "wake":
                with engine_lock:
                    w_stats = engine.wake_to_gpu() if (engine.use_cuda and engine.is_parked) else {"wake_to_gpu_ms": 0.0}
                with state_lock:
                    cpu_auto_parked[0] = False
                    last_activity[0] = time.monotonic()
                v_dict, v_mib = _vram_payload(engine, mem_before=mem_before)
                _emit(
                    out_lock,
                    {
                        "event": "woke",
                        "id": req_id,
                        "parked": bool(engine.is_parked),
                        "wake_ms": float(w_stats.get("wake_to_gpu_ms", 0.0)),
                        "vram": v_dict,
                        "vram_mib": v_mib,
                    },
                )
                continue

            if cmd == "synth":
                text = str(item.get("text") or "").strip()
                if not text:
                    _emit(out_lock, {"event": "done", "id": req_id, "cancelled": False, "chunks": 0, "total_ms": 0.0})
                    continue

                with state_lock:
                    if req_id and req_id in cancelled_ids:
                        cancelled_ids.discard(req_id)
                        _emit(out_lock, {"event": "done", "id": req_id, "cancelled": True, "chunks": 0, "total_ms": 0.0})
                        continue
                    active_req_id[0] = req_id
                    active_cancel.clear()
                    synth_busy[0] = True
                    cpu_auto_parked[0] = False
                    last_activity[0] = time.monotonic()

                acoustics = str(item.get("acoustics") or "mainframe_hall").strip().lower()
                reverb = acoustics != "dry_cinema"
                speed_pct = max(70, min(150, int(item.get("speed") or 100)))
                eng_speed = max(0.65, min(1.45, engine.cfg.speed * (speed_pct / 100.0)))
                nfe = int(item.get("nfe_step") or engine.cfg.nfe_step)
                seed = int(item.get("seed") if item.get("seed") is not None else engine.cfg.seed)
                park_after = bool(item.get("park_after", False))

                t_req = time.perf_counter()
                sent_chunks = 0
                was_cancelled = False
                try:
                    with engine_lock:
                        was_parked_req = bool(engine.is_parked)
                        for ch in engine.synthesize_stream(
                            text,
                            reverb=reverb,
                            seed=seed,
                            nfe_step=nfe,
                            speed=eng_speed,
                        ):
                            if stop_all.is_set() or active_cancel.is_set():
                                was_cancelled = True
                                break
                            pcm_bytes = _float32_to_pcm16_bytes(ch.audio)
                            if stop_all.is_set() or active_cancel.is_set():
                                was_cancelled = True
                                break
                            b64 = base64.b64encode(pcm_bytes).decode("ascii")
                            chunk_payload = {
                                "event": "chunk",
                                "id": req_id,
                                "index": int(ch.index),
                                "total": int(ch.total_sentences),
                                "is_final": bool(ch.is_final),
                                "sample_rate": int(ch.sample_rate),
                                "pcm16_b64": b64,
                                "elapsed_ms": float(ch.elapsed_since_start_ms),
                            }
                            if sent_chunks == 0:
                                chunk_payload["wake_ms"] = float(getattr(engine, "_last_wake_ms", 0.0))
                                chunk_payload["was_parked"] = was_parked_req
                            _emit(out_lock, chunk_payload)
                            sent_chunks += 1
                            if stop_all.is_set() or active_cancel.is_set():
                                was_cancelled = True
                                break
                        if park_after and engine.use_cuda and not engine.is_parked:
                            engine.park_to_ram()
                            _trim_working_set()
                    total_ms = round((time.perf_counter() - t_req) * 1000.0, 2)
                    v_dict, v_mib = _vram_payload(engine, mem_before=mem_before)
                    _emit(
                        out_lock,
                        {
                            "event": "done",
                            "id": req_id,
                            "cancelled": was_cancelled,
                            "chunks": sent_chunks,
                            "total_ms": total_ms,
                            "parked": bool(engine.is_parked),
                            "vram": v_dict,
                            "vram_mib": v_mib,
                        },
                    )
                except Exception as exc:
                    _emit(
                        out_lock,
                        {
                            "event": "error",
                            "id": req_id,
                            "error": f"{type(exc).__name__}: {exc}",
                        },
                    )
                finally:
                    with state_lock:
                        active_req_id[0] = None
                        synth_busy[0] = False
                        last_activity[0] = time.monotonic()

    worker = threading.Thread(target=_worker_main, name="espeech-worker", daemon=True)
    parker = threading.Thread(target=_idle_parker, name="espeech-parker", daemon=True)
    worker.start()
    parker.start()

    v_dict_ready, v_mib_ready = _vram_payload(engine, mem_before=mem_before)
    _emit(
        out_lock,
        {
            "event": "ready",
            "version": "espeech-skynet-v23",
            "device": engine.active_device,
            "pid": os.getpid(),
            "parked": bool(engine.is_parked),
            "sample_rate": int(engine.sr),
            "nfe_step": int(engine.cfg.nfe_step),
            "load_ms": load_ms,
            "warmup_ms": warmup_ms,
            "warmup_deferred": defer_warmup,
            "bg_warmup": bg_warmup,
            "vram": v_dict_ready,
            "vram_mib": v_mib_ready,
        },
    )
    if bg_warmup and not stop_all.is_set():
        work_queue.put({"cmd": "_bg_warmup", "id": ""})

    try:
        for raw_line in sys.stdin:
            if stop_all.is_set():
                break
            line = raw_line.strip()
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
                v_dict, v_mib = _vram_payload(engine, mem_before=mem_before)
                _emit(
                    out_lock,
                    {
                        "event": "pong",
                        "id": req_id,
                        "device": engine.active_device,
                        "pid": os.getpid(),
                        "parked": bool(engine.is_parked),
                        "vram": v_dict,
                        "vram_mib": v_mib,
                    },
                )
            elif cmd == "status":
                with state_lock:
                    cur_idle = idle_park_box[0]
                v_dict, v_mib = _vram_payload(engine, mem_before=mem_before)
                _emit(
                    out_lock,
                    {
                        "event": "status",
                        "id": req_id,
                        "device": engine.active_device,
                        "pid": os.getpid(),
                        "parked": bool(engine.is_parked),
                        "idle_park_sec": cur_idle,
                        "vram": v_dict,
                        "vram_mib": v_mib,
                    },
                )
            elif cmd == "set_idle_sec":
                raw_val = req.get("idle_sec")
                try:
                    new_sec = max(0.0, float(raw_val))
                except (TypeError, ValueError):
                    _emit(out_lock, {"event": "error", "id": req_id, "error": "invalid_idle_sec"})
                    continue
                with state_lock:
                    idle_park_box[0] = new_sec
                _emit(
                    out_lock,
                    {
                        "event": "idle_updated",
                        "id": req_id,
                        "idle_sec": new_sec,
                    },
                )
            elif cmd == "cancel":
                target_id = str(req.get("target_id") or req_id or "")
                with state_lock:
                    if not target_id or active_req_id[0] == target_id:
                        active_cancel.set()
                    if target_id:
                        cancelled_ids.add(target_id)
                _emit(out_lock, {"event": "cancelled", "id": req_id, "target_id": target_id})
            elif cmd in ("synth", "park", "wake"):
                work_queue.put(req)
            elif cmd == "shutdown":
                with state_lock:
                    active_cancel.set()
                stop_all.set()
                work_queue.put(None)
                worker.join(timeout=5.0)
                with engine_lock:
                    if engine.use_cuda and not engine.is_parked:
                        try:
                            engine.park_to_ram()
                        except Exception:
                            pass
                v_dict, _v_mib = _vram_payload(engine, parked_override=True)
                _emit(out_lock, {"event": "bye", "id": req_id, "vram": v_dict, "vram_mib": 0.0})
                return 0
            else:
                _emit(out_lock, {"event": "error", "id": req_id, "error": f"unknown_cmd: {cmd}"})
    finally:
        stop_all.set()
        active_cancel.set()
        work_queue.put(None)
        worker.join(timeout=3.0)
        try:
            with engine_lock:
                if engine.use_cuda and not engine.is_parked:
                    engine.park_to_ram()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
