"""Offline VRAM Governor, hardware tier classifier (Tier 0..3), laptop battery instinct,
and branded native `SkynetVSEngine.exe` launcher discovery.

Strictly zero third-party or heavy imports (pure stdlib + ctypes).
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import sys
import threading

ENGINE_HOST_FILENAME = "SkynetVSEngine.exe"
ENGINE_HOST_SHA256 = "09c8588b8c1a331d6a6be518919422f08c8dfbafb81ac6e5ccf0abdf205cbaae"
DEFAULT_BATTERY_IDLE_CAP_SEC = 15
DEFAULT_ECO_BATTERY_MODE = True
MIN_FREE_VRAM_FOR_CUDA_8B_MIB = 6200.0

_DISABLE_TOKENS = frozenset({"0", "disabled", "off", "false", "none"})
_ENGINE_HOST_SHA_LOCK = threading.Lock()
_ENGINE_HOST_SHA_CACHE: dict[tuple[str, int, int], bool] = {}


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    """Win32 SYSTEM_POWER_STATUS ABI (first 4 fields strictly BYTE/c_ubyte, then two DWORDs)."""

    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


def parse_system_power_status_v2(
    ac_line_status: int,
    battery_flag: int,
    battery_life_percent: int,
    system_status_flag: int = 0,
) -> dict[str, object]:
    """Decode raw Win32 SYSTEM_POWER_STATUS bytes with strict desktop-PC shield.

    Desktop PCs report `ACLineStatus=1, BatteryFlag=128 (no system battery), BatteryLifePercent=255`.
    """
    ac_val = int(ac_line_status) & 0xFF
    flag_val = int(battery_flag) & 0xFF
    pct_val = int(battery_life_percent) & 0xFF
    sys_flag = int(system_status_flag) & 0xFF

    has_battery = (flag_val != 255) and ((flag_val & 128) == 0)
    on_battery = bool(has_battery and ac_val == 0)
    battery_percent: int | None = int(pct_val) if (has_battery and pct_val <= 100) else None
    return {
        "has_battery": bool(has_battery),
        "on_battery": bool(on_battery),
        "ac_online": bool(not on_battery),
        "battery_percent": battery_percent,
        "battery_saver": bool(has_battery and (sys_flag & 1) != 0),
    }


def read_system_power_status_v2() -> dict[str, object]:
    """Read live Windows power/battery state via kernel32.GetSystemPowerStatus (< 0.05 ms)."""
    fallback: dict[str, object] = {
        "has_battery": False,
        "on_battery": False,
        "ac_online": True,
        "battery_percent": None,
        "battery_saver": False,
    }
    if os.name != "nt":
        return fallback
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = k32.GetSystemPowerStatus
        fn.argtypes = (ctypes.POINTER(_SYSTEM_POWER_STATUS),)
        fn.restype = wintypes.BOOL
        sps = _SYSTEM_POWER_STATUS()
        if not fn(ctypes.byref(sps)):
            return fallback
        return parse_system_power_status_v2(
            sps.ACLineStatus,
            sps.BatteryFlag,
            sps.BatteryLifePercent,
            sps.SystemStatusFlag,
        )
    except Exception:
        return fallback


def classify_hardware_tier_v2(
    *,
    dedicated_vram_mb: float,
    ram_total_gb: float,
    has_discrete_gpu: bool,
) -> tuple[int, str]:
    """Classify host PC into Hardware Tier 0..3 for automatic VRAM & battery tuning."""
    vram = max(0.0, float(dedicated_vram_mb or 0.0))
    ram = max(0.0, float(ram_total_gb or 0.0))
    discrete = bool(has_discrete_gpu)
    if discrete and vram >= 11264.0:
        return (3, "tier3_flagship")
    if discrete and 3584.0 <= vram < 11264.0:
        return (2, "tier2_gaming")
    if ram >= 11.0:
        return (1, "tier1_laptop_cpu")
    return (0, "tier0_eco")


def _is_verified_engine_host_exe(cand: Path) -> bool:
    """Verify candidate is a regular non-link file whose SHA-256 matches pinned ENGINE_HOST_SHA256."""
    try:
        if not os.path.lexists(cand):
            return False
        if cand.is_symlink():
            return False
        is_junc = getattr(cand, "is_junction", None)
        if callable(is_junc) and is_junc():
            return False
        lst = os.lstat(cand)
        if getattr(lst, "st_file_attributes", 0) & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT
            return False
        if not cand.is_file():
            return False
        st = cand.stat()
        resolved = str(cand.resolve())
        cache_key = (resolved, int(st.st_mtime_ns), int(st.st_size))
        with _ENGINE_HOST_SHA_LOCK:
            cached = _ENGINE_HOST_SHA_CACHE.get(cache_key)
        if cached is not None:
            return cached
        digest = hashlib.sha256(cand.read_bytes()).hexdigest()
        ok = digest == ENGINE_HOST_SHA256
        with _ENGINE_HOST_SHA_LOCK:
            if len(_ENGINE_HOST_SHA_CACHE) > 64:
                _ENGINE_HOST_SHA_CACHE.clear()
            _ENGINE_HOST_SHA_CACHE[cache_key] = ok
        return ok
    except OSError:
        return False


def discover_engine_host_exe(assets_root: Path | None = None) -> Path | None:
    """Locate and SHA-256-verify bundled `SkynetVSEngine.exe` (returns None for clean dev fallback)."""
    env_raw = os.environ.get("SKYNETVS_ENGINE_HOST_EXE")
    if env_raw is not None:
        stripped = str(env_raw).strip()
        if not stripped or stripped.lower() in _DISABLE_TOKENS:
            return None
        cand = Path(stripped)
        return cand if _is_verified_engine_host_exe(cand) else None

    candidates: list[Path] = []
    try:
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "_internal" / "assets" / ENGINE_HOST_FILENAME)
        if exe_dir.name.startswith("slot-"):
            candidates.append(exe_dir.parent / "assets" / ENGINE_HOST_FILENAME)
    except Exception:
        pass

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        try:
            candidates.append(Path(meipass) / "assets" / ENGINE_HOST_FILENAME)
        except Exception:
            pass

    if assets_root is not None:
        try:
            ar = Path(assets_root)
            candidates.append(ar / ENGINE_HOST_FILENAME)
            if ar.name != "assets":
                candidates.append(ar / "assets" / ENGINE_HOST_FILENAME)
        except Exception:
            pass

    for cand in candidates:
        if _is_verified_engine_host_exe(cand):
            return cand
    return None


def build_engine_launch_cmd(
    py_exe: Path,
    daemon_py: Path,
    daemon_args: list[str],
    *,
    role: str,
    assets_root: Path | None = None,
) -> tuple[list[str], bool]:
    """Build subprocess argv for a neural sidecar worker (`SkynetVSEngine.exe` or direct `py_exe`)."""
    clean_role = str(role or "core").strip().lower()
    if clean_role not in ("stt", "tts", "core"):
        clean_role = "core"
    tail = ["-I", "-B", str(daemon_py), *(str(a) for a in daemon_args)]
    host_exe = discover_engine_host_exe(assets_root=assets_root)
    if host_exe is not None:
        return (
            [str(host_exe), "--python-exe", str(py_exe), "--role", clean_role, "--", *tail],
            True,
        )
    return ([str(py_exe), *tail], False)


class VramGovernorV2:
    """Stateless VRAM & battery governor policies for STT/TTS sidecar daemons."""

    @staticmethod
    def effective_idle_park_sec(
        user_idle_sec: int,
        *,
        on_battery: bool,
        eco_battery_mode: bool,
        battery_cap_sec: int = DEFAULT_BATTERY_IDLE_CAP_SEC,
    ) -> int:
        """Compute live VRAM idle-park timeout without mutating user-saved preferences."""
        base = max(0, int(user_idle_sec))
        cap = max(1, int(battery_cap_sec))
        if bool(on_battery) and bool(eco_battery_mode):
            if base == 0:
                return cap
            return min(base, cap)
        return base

    @staticmethod
    def should_evict_peer_before_wake(
        tier: int,
        vram_total_mb: float,
        peer_vram_mb: float,
    ) -> bool:
        """Return True on 4-8 GB VRAM cards (Tier <= 2) to evict idle peer before cold GPU wake."""
        vram_tot = float(vram_total_mb or 0.0)
        peer = float(peer_vram_mb or 0.0)
        return bool(int(tier) <= 2 and 0.0 < vram_tot < 9216.0 and peer > 0.0)

    @staticmethod
    def has_enough_free_vram_for_llm_8b(
        *,
        gpu_vram_total_mb: float,
        gpu_vram_used_mb: float,
        min_free_mib: float = MIN_FREE_VRAM_FOR_CUDA_8B_MIB,
    ) -> bool:
        """Return False when discrete GPU free VRAM headroom is below 6200 MiB before cold cuda_8b wake."""
        tot = float(gpu_vram_total_mb or 0.0)
        used = max(0.0, float(gpu_vram_used_mb or 0.0))
        if tot <= 0.0:
            return True
        return max(0.0, tot - used) >= float(min_free_mib)


def query_gpu_free_vram_mib_v2() -> float | None:
    """Fast read-only ctypes probe for current GPU free VRAM (MiB) via NVML or nvcuda (zero subprocesses)."""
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
    if nvml is not None:
        class _NvmlMem(ctypes.Structure):
            _fields_ = [
                ("total", ctypes.c_ulonglong),
                ("free", ctypes.c_ulonglong),
                ("used", ctypes.c_ulonglong),
            ]

        inited = False
        try:
            if int(nvml.nvmlInit_v2()) == 0:
                inited = True
                handle = ctypes.c_void_p()
                if int(nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle))) == 0:
                    mem = _NvmlMem()
                    if int(nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(mem))) == 0 and mem.total > 0:
                        return round(float(mem.free) / (1024.0 * 1024.0), 1)
        except Exception:
            pass
        finally:
            if inited:
                try:
                    nvml.nvmlShutdown()
                except Exception:
                    pass
    try:
        lib = ctypes.WinDLL("nvcuda.dll")
        fn = lib.cuMemGetInfo_v2
        fn.argtypes = (ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t))
        fn.restype = ctypes.c_int
        free_b = ctypes.c_size_t(0)
        total_b = ctypes.c_size_t(0)
        if int(fn(ctypes.byref(free_b), ctypes.byref(total_b))) == 0 and total_b.value > 0:
            return round(float(free_b.value) / (1024.0 * 1024.0), 1)
    except Exception:
        pass
    return None
