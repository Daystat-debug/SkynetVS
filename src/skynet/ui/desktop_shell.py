"""Production Desktop 3.2 shell bound to a single skynet.desk.Desktop owner.

Strict single-instance lifecycle:
- Reuses Desktop's single Host, Console, Windows port, Speech, Tray, and profile DB.
- Owns ONE native Orb widget transferred between CompactCompanion and ExpandedWindow.
- Enables real I06 calendar reminder revision, real Reminders/Timer, Core Chat,
  Learning/Memory, Windows/Recording, Settings (R39/F06), and Voice/Diagnostics.
- Never uses synthetic VoiceState, fake recording timers, fixed clocks, or verification imports.
"""
from __future__ import annotations

from dataclasses import replace as dc_replace
import ctypes
from ctypes import wintypes
import math
import os
from pathlib import Path
import re
import struct
import threading
import time

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

from PySide6.QtCore import QObject, QRect, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from skynet.indication import Core, Mic, VoiceState
from .compact import EDGE_PAD, ORB_COLLAPSED_SIDE
from .coordinator import DesktopShellCoordinator
from .hotkey import GlobalHotkeyManager
from .icons import load_app_icon, make_icon
from .theme import DESKTOP_QSS, style_dark_menu
from .pages import (
    APP_VERSION,
    AUTOSAVE_RECORDING_SPOKEN,
    AUTOSAVE_SCREENSHOT_SPOKEN,
    CoreChatPage,
    DiagnosticsPage,
    Import089Wizard,
    LabUpdatePanel,
    LearningPage,
    RemindersPage,
    SettingsPage,
    TunnelsPage,
    WindowsRecordingPage,
    _check_safe_local_dir,
    autosave_user_recording,
    autosave_user_screenshot,
    copy_screenshot_to_clipboard,
    user_recordings_dir,
    user_screenshots_dir,
)
from .service import HostCommandService, VoiceSourceAdapter
from .state import BehaviorMode, PendingClarification, PendingDictation, StageTelemetrySnapshot, SurfaceMode, VoiceSuggestion


_WAITING_LABELS: dict[str, str] = {
    "capture_start": "Подготавливаю запись…",
    "close_busy": "Проверяю закрытие окна…",
    "window_lookup": "Проверяю активное окно…",
    "close_lookup": "Сверяю окно и программу…",
    "launch_lookup": "Проверяю программу для запуска…",
    "launch_busy": "Запускаю программу и проверяю окно…",
    "copy_busy": "Сохраняю копию записи…",
    "media_lookup": "Ищу активный проигрыватель…",
    "media_busy": "Отправляю команду проигрывателю…",
    "yandex_music_launch": "Запускаю Яндекс Музыку…",
    "audio_busy": "Проверяю остановку звука…",
    "recording_busy": "Завершаю запись и проверяю файл…",
}

_QUEUE_BARRIER_SKILLS = frozenset({
    "APPEND_DRAFT",
    "PRESS_ENTER",
    "PRESS_TAB",
    "PRESS_BACKSPACE",
    "DICTATION_MODE_ON",
    "CLOSE_ACTIVE_WINDOW",
})
_QUEUE_AUDIO_UNDUCK_SKILLS = frozenset({
    "MUSIC_PLAY",
    "UNMUTE",
    "SET_VOLUME",
    "VOLUME_UP",
    "VOLUME_DOWN",
})
_QUEUE_READ_SKILLS = frozenset({
    "CLOCK_TIME",
    "CLOCK_DATE",
    "ACTIVE_WINDOW_INFO",
    "TIMER_STATUS",
    "LIST_REMINDERS",
    "WEATHER",
    "SHOW_IP",
    "SYSTEM_STATUS",
    "GREET",
})
_QUEUE_STOP_WORDS = frozenset({"стоп", "отмена", "отменить", "отбой", "хватит"})


class _DevTunnelSignalBridge(QObject):
    progress = Signal(int, str)
    finished = Signal(int, object)


class _CognitiveSignalBridge(QObject):
    delta = Signal(int, str)
    finished = Signal(int, object)


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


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


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _PROCESSOR_POWER_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Number", ctypes.c_ulong),
        ("MaxMhz", ctypes.c_ulong),
        ("CurrentMhz", ctypes.c_ulong),
        ("MhzLimit", ctypes.c_ulong),
        ("MaxIdleState", ctypes.c_ulong),
        ("CurrentIdleState", ctypes.c_ulong),
    ]


class _NVML_UTILIZATION(ctypes.Structure):
    _fields_ = [
        ("gpu", ctypes.c_uint),
        ("memory", ctypes.c_uint),
    ]


class _NVML_MEMORY(ctypes.Structure):
    _fields_ = [
        ("total", ctypes.c_uint64),
        ("free", ctypes.c_uint64),
        ("used", ctypes.c_uint64),
    ]


class _MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


class _PDH_FMT_VALUE_UNION(ctypes.Union):
    _fields_ = [
        ("longValue", ctypes.c_long),
        ("doubleValue", ctypes.c_double),
        ("largeValue", ctypes.c_longlong),
        ("AnsiStringValue", ctypes.c_char_p),
        ("WideStringValue", wintypes.LPCWSTR),
    ]


class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [
        ("CStatus", wintypes.DWORD),
        ("value", _PDH_FMT_VALUE_UNION),
    ]


class _PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [
        ("szName", wintypes.LPWSTR),
        ("FmtValue", _PDH_FMT_COUNTERVALUE),
    ]


class _ADLAdapterInfo(ctypes.Structure):
    _fields_ = [
        ("iSize", ctypes.c_int),
        ("iAdapterIndex", ctypes.c_int),
        ("strUDID", ctypes.c_char * 256),
        ("iBusNumber", ctypes.c_int),
        ("iDeviceNumber", ctypes.c_int),
        ("iFunctionNumber", ctypes.c_int),
        ("iVendorID", ctypes.c_int),
        ("strAdapterName", ctypes.c_char * 256),
        ("strDisplayName", ctypes.c_char * 256),
        ("iPresent", ctypes.c_int),
        ("iExist", ctypes.c_int),
        ("strDriverPath", ctypes.c_char * 256),
        ("strDriverPathExt", ctypes.c_char * 256),
        ("strPNPString", ctypes.c_char * 256),
        ("iOSDisplayIndex", ctypes.c_int),
    ]


class _ADLSingleSensorData(ctypes.Structure):
    _fields_ = [
        ("supported", ctypes.c_int),
        ("value", ctypes.c_int),
    ]


class _ADLPMLogDataOutput(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_int),
        ("sensors", _ADLSingleSensorData * 256),
    ]


_ADL_ALLOC_CALLBACK = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_int)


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

# Strictly ctypes.c_long (NEVER ctypes.HRESULT!) so DXGI_ERROR_NOT_FOUND (0x887A0002) never raises OSError.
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


def _com_vtable_fn(ptr_val: int, vtable_index: int, proto):
    vtbl = ctypes.cast(ptr_val, ctypes.POINTER(ctypes.c_void_p)).contents.value
    if not vtbl:
        raise OSError("null COM vtable")
    fn_ptr = ctypes.cast(vtbl, ctypes.POINTER(ctypes.c_void_p))[vtable_index]
    if not fn_ptr:
        raise OSError("null COM method")
    return proto(fn_ptr)


def _com_release(ptr_val: int) -> None:
    if not ptr_val:
        return
    try:
        _com_vtable_fn(ptr_val, 2, _COM_RELEASE)(ptr_val)
    except Exception:
        pass


def _select_primary_dxgi_adapter(adapters: list[dict[str, object]]) -> dict[str, object] | None:
    """Pick primary hardware DXGI adapter, ignoring software/Microsoft Basic Render Driver adapters."""
    best: dict[str, object] | None = None
    best_key: tuple[int, int, int] = (-1, -1, -1)
    for ad in adapters:
        flags = int(ad.get("flags", 0) or 0)
        vendor_id = int(ad.get("vendor_id", 0) or 0)
        if (flags & 2) != 0 or vendor_id == 0x1414:
            continue
        ded = max(0, int(ad.get("dedicated_vram_bytes", 0) or 0))
        shr = max(0, int(ad.get("shared_mem_bytes", 0) or 0))
        key = (1 if ded >= (1024 ** 3) else 0, ded, shr)
        if key > best_key:
            best_key = key
            best = ad
    return best


def _shorten_gpu_name(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"\(R\)|\(TM\)|®|™", "", s, flags=re.I)
    s = " ".join(s.split())
    low = s.lower()
    for pref in ("nvidia geforce ", "nvidia ", "geforce "):
        if low.startswith(pref):
            return s[len(pref):].strip()
    if low in ("amd radeon graphics", "radeon graphics"):
        return "Radeon iGPU"
    if low.startswith("amd radeon rx "):
        return s[len("amd radeon "):].strip()
    if low.startswith("amd radeon "):
        rest = s[len("amd "):].strip()
        if rest.lower().endswith(" graphics") and rest.lower() != "radeon graphics":
            rest = rest[:-9].strip()
        return rest
    if low.startswith("amd "):
        return s[4:].strip()
    if low.startswith("intel "):
        rest = s[6:].strip()
        rlow = rest.lower()
        if rlow.startswith("arc ") or rlow.startswith("iris "):
            if rlow.endswith(" graphics"):
                rest = rest[:-9].strip()
            return rest
        if rlow == "uhd graphics":
            return "Intel UHD"
        if rlow.startswith("uhd graphics "):
            return "UHD " + rest[len("uhd graphics "):].strip()
        if rlow == "hd graphics":
            return "Intel HD"
        if rlow.startswith("hd graphics "):
            return "HD " + rest[len("hd graphics "):].strip()
        if rlow.endswith(" graphics"):
            rest = rest[:-9].strip()
        return rest
    return s


def _shorten_cpu_brand(raw_name: str) -> str:
    """Compact Windows ProcessorNameString into a crisp <=22-char HUD title (0 child processes)."""
    s = str(raw_name or "").strip()
    if not s:
        return ""
    s = re.sub(r"@.*$", "", s)
    s = re.sub(r"\(R\)|\(TM\)|®|™", "", s, flags=re.I)
    s = re.sub(r"\b\d+(?:st|nd|rd|th)\s+Gen\b", "", s, flags=re.I)
    s = re.sub(r"\b\d+-Cores?\b", "", s, flags=re.I)
    s = re.sub(r"\b(?:AMD|Intel|Processor|CPU)\b", "", s, flags=re.I)
    s = " ".join(s.split()).strip(" -·")
    if not s:
        return ""
    s = s.upper()
    s = re.sub(r"\bI([3579])(?=-|\b)", r"i\1", s)
    if len(s) > 22:
        s = s[:21].rstrip(" -·") + "…"
    return s


def _read_cpu_registry_info() -> tuple[str, str]:
    """Read (ProcessorNameString, VendorIdentifier) once from HKLM registry via stdlib winreg (< 0.1 ms)."""
    if os.name != "nt" or winreg is None:
        return ("", "")
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            try:
                raw_name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0] or "").strip()
            except OSError:
                raw_name = ""
            try:
                vendor = str(winreg.QueryValueEx(key, "VendorIdentifier")[0] or "").strip()
            except OSError:
                vendor = ""
            return (raw_name, vendor)
    except OSError:
        return ("", "")


def _decode_c_str(raw: bytes) -> str:
    head = raw.split(b"\x00", 1)[0]
    if not head:
        return ""
    try:
        return head.decode("utf-8").strip()
    except UnicodeDecodeError:
        return head.decode("latin-1", errors="ignore").strip()


def _valid_cpu_temp_c(val: float) -> int | None:
    if not math.isfinite(val):
        return None
    rounded = int(round(val))
    return rounded if 15 <= rounded <= 115 else None


def _parse_coretemp_shm_buf(buf: bytes) -> int | None:
    if len(buf) < 2686:
        return None
    ui_core_cnt = int(struct.unpack_from("<I", buf, 1536)[0])
    if ui_core_cnt <= 0 or ui_core_cnt > 256:
        return None
    uc_fahr = int(buf[2684])
    uc_delta = int(buf[2685])
    tj_max = int(struct.unpack_from("<I", buf, 1024)[0])
    temps = struct.unpack_from(f"<{ui_core_cnt}f", buf, 1544)
    valid: list[float] = []
    for raw_t in temps:
        if not math.isfinite(raw_t):
            continue
        if not uc_delta and raw_t == 0.0:
            continue
        c_val = (float(tj_max) - float(raw_t)) if (uc_delta and tj_max > 0) else float(raw_t)
        if uc_fahr:
            c_val = (c_val - 32.0) * 5.0 / 9.0
        if 15.0 <= c_val <= 115.0:
            valid.append(c_val)
    return _valid_cpu_temp_c(max(valid)) if valid else None


def _parse_mahm_shm_buf(buf: bytes) -> int | None:
    if len(buf) < 20:
        return None
    sig, _ver, hdr_size, num_entries, entry_size = struct.unpack_from("<5I", buf, 0)
    if sig != 0x4D41484D or hdr_size < 20 or entry_size < 1304 or num_entries <= 0:
        return None
    best_prio = 99
    best_val: int | None = None
    buf_len = len(buf)
    for i in range(min(int(num_entries), 1024)):
        off = int(hdr_size) + i * int(entry_size)
        if off + 1304 > buf_len:
            break
        name = _decode_c_str(buf[off : off + 260]).lower()
        unit = _decode_c_str(buf[off + 260 : off + 520]).lower().replace(" ", "")
        if unit not in ("°c", "c", "°с") and "°c" not in unit:
            continue
        prio = 99
        if name in ("cpu temperature", "cpu package", "cpu package temperature"):
            prio = 1
        elif "cpu" in name and ("temperature" in name or "package" in name) and "gpu" not in name and "vrm" not in name:
            prio = 2
        if prio >= best_prio:
            continue
        t_int = _valid_cpu_temp_c(float(struct.unpack_from("<f", buf, off + 1300)[0]))
        if t_int is not None:
            best_prio, best_val = prio, t_int
            if prio == 1:
                break
    return best_val


def _parse_hwinfo_shm_buf(buf: bytes) -> int | None:
    if len(buf) < 44:
        return None
    sig, _ver, _rev, _poll, sens_off, sens_sz, sens_cnt, read_off, read_sz, read_cnt = struct.unpack_from("<3Iq6I", buf, 0)
    if sig != 0x53695748 or read_sz < 292 or read_cnt <= 0:
        return None
    buf_len = len(buf)
    sensors: dict[int, str] = {}
    if sens_sz >= 264 and sens_cnt > 0:
        for i in range(min(int(sens_cnt), 512)):
            soff = int(sens_off) + i * int(sens_sz)
            if soff + 264 > buf_len:
                break
            s_orig = _decode_c_str(buf[soff + 8 : soff + 136]).lower()
            s_user = _decode_c_str(buf[soff + 136 : soff + 264]).lower()
            sensors[i] = f"{s_orig} {s_user}".strip()
    best_prio = 99
    best_val: int | None = None
    for i in range(min(int(read_cnt), 4096)):
        roff = int(read_off) + i * int(read_sz)
        if roff + 292 > buf_len:
            break
        r_type, s_idx, _r_id = struct.unpack_from("<3I", buf, roff)
        if r_type != 1:  # SENSOR_TYPE_TEMP
            continue
        lbl = f"{_decode_c_str(buf[roff + 12 : roff + 140]).lower()} {_decode_c_str(buf[roff + 140 : roff + 268]).lower()}".strip()
        unit = _decode_c_str(buf[roff + 268 : roff + 284]).lower()
        raw_val = float(struct.unpack_from("<d", buf, roff + 284)[0])
        if not math.isfinite(raw_val):
            continue
        if "f" in unit and "c" not in unit:
            raw_val = (raw_val - 32.0) * 5.0 / 9.0
        t_int = _valid_cpu_temp_c(raw_val)
        if t_int is None:
            continue
        s_name = sensors.get(int(s_idx), "")
        if any(bad in lbl for bad in ("gpu", "nvme", "ssd", "drive", "dimm", "vrm", "mos", "pch", "chipset", "water", "liquid")):
            continue
        if any(bad in s_name for bad in ("gpu", "geforce", "radeon", "nvme", "ssd", "drive")) and "cpu" not in lbl:
            continue
        prio = 99
        if any(k in lbl for k in ("tctl/tdie", "cpu package", "cpu (tctl", "core package")):
            prio = 1
        elif any(k in lbl for k in ("tdie", "tctl", "cpu die", "cpu temperature", "core max")):
            prio = 2
        elif "cpu" in lbl and "socket" not in lbl and "aux" not in lbl:
            prio = 3
        elif "cpu" in s_name and any(k in lbl for k in ("package", "core", "ccd", "tctl", "tdie", "cpu")):
            prio = 4
        if prio < best_prio:
            best_prio, best_val = prio, t_int
            if prio == 1:
                break
    return best_val


class _AmdAdlCpuTempReader:
    """User-mode AMD Ryzen CPU/SoC temperature reader via system atiadlxx.dll (0 admin, 0 Ring-0)."""

    _ADL_PMLOG_TEMPERATURE_SOC = 29
    _ADL_PMLOG_TEMPERATURE_CPU = 32
    _AMD_VENDOR_IDS = (1002, 0x1002)
    _DISCRETE_ADAPTER_TOKENS = (" rx ", " pro ", " vega 56", " vega 64", " r9 ", " r7 ", " r5 ", " hd ", " instinct", " firepro")

    def __init__(self, *, cpu_vendor: str = "", cpu_raw_name: str = "", dll_paths: tuple[str, ...] | None = None, dll_loader=None) -> None:
        self._cpu_vendor = str(cpu_vendor or "").strip()
        self._cpu_raw_name = str(cpu_raw_name or "").strip()
        v_low, n_low = self._cpu_vendor.lower(), self._cpu_raw_name.lower()
        self._is_amd_cpu = v_low == "authenticamd" or "amd" in n_low or "ryzen" in n_low
        self._dll_paths = tuple(dll_paths) if dll_paths is not None else (r"C:\Windows\System32\atiadlxx.dll",)
        self._dll_loader = dll_loader
        self._dll = None
        self._ctx = ctypes.c_void_p(0)
        self._adapter_index = -1
        self._use_soc_fallback = False
        self._alloc_bufs: list = []
        self._alloc_cb = _ADL_ALLOC_CALLBACK(self._alloc_mem)
        self._permanently_unavailable = (os.name != "nt") or (not self._is_amd_cpu)
        self.available = False
        if not self._permanently_unavailable:
            self._open()

    def _alloc_mem(self, size: int) -> int:
        buf = ctypes.create_string_buffer(max(1, int(size)))
        self._alloc_bufs.append(buf)
        return ctypes.addressof(buf)

    @classmethod
    def _is_integrated_amd_adapter(cls, adapter_name: str) -> bool:
        low = " ".join(str(adapter_name or "").lower().split())
        if not low or any(tok in f" {low} " for tok in cls._DISCRETE_ADAPTER_TOKENS):
            return False
        return ("radeon(tm) graphics" in low) or ("radeon graphics" in low)

    @staticmethod
    def _valid_temp_c(val: int) -> int | None:
        iv = int(val)
        return iv if 15 <= iv <= 115 else None

    def _load_dll(self):
        loader = self._dll_loader if callable(self._dll_loader) else ctypes.CDLL
        for cand in self._dll_paths:
            if not cand:
                continue
            try:
                return loader(cand)
            except OSError:
                continue
        return None

    def _open(self) -> bool:
        if self._permanently_unavailable or not self._is_amd_cpu:
            return False
        if self._ctx.value and self._dll is not None and self._adapter_index >= 0:
            self.available = True
            return True
        dll = self._load_dll()
        if dll is None:
            self._permanently_unavailable = True
            self.available = False
            return False
        ctx = ctypes.c_void_p(0)
        try:
            if isinstance(dll, ctypes.CDLL):
                dll.ADL2_Main_Control_Create.argtypes = (_ADL_ALLOC_CALLBACK, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
                dll.ADL2_Main_Control_Create.restype = ctypes.c_int
                dll.ADL2_Main_Control_Destroy.argtypes = (ctypes.c_void_p,)
                dll.ADL2_Main_Control_Destroy.restype = ctypes.c_int
                dll.ADL2_Adapter_NumberOfAdapters_Get.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))
                dll.ADL2_Adapter_NumberOfAdapters_Get.restype = ctypes.c_int
                dll.ADL2_Adapter_AdapterInfo_Get.argtypes = (ctypes.c_void_p, ctypes.POINTER(_ADLAdapterInfo), ctypes.c_int)
                dll.ADL2_Adapter_AdapterInfo_Get.restype = ctypes.c_int
                dll.ADL2_New_QueryPMLogData_Get.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(_ADLPMLogDataOutput))
                dll.ADL2_New_QueryPMLogData_Get.restype = ctypes.c_int

            if int(dll.ADL2_Main_Control_Create(self._alloc_cb, 1, ctypes.byref(ctx))) != 0 or not ctx.value:
                self._alloc_bufs.clear()
                self._permanently_unavailable = True
                self.available = False
                return False

            num_adapters = ctypes.c_int(0)
            if int(dll.ADL2_Adapter_NumberOfAdapters_Get(ctx, ctypes.byref(num_adapters))) != 0 or num_adapters.value <= 0:
                dll.ADL2_Main_Control_Destroy(ctx)
                self._alloc_bufs.clear()
                self._permanently_unavailable = True
                self.available = False
                return False

            count = min(int(num_adapters.value), 64)
            arr = (_ADLAdapterInfo * count)()
            rc_info = int(dll.ADL2_Adapter_AdapterInfo_Get(ctx, arr, ctypes.sizeof(arr)))
            # Release any temporary allocator buffers immediately after one-shot AdapterInfo_Get
            self._alloc_bufs.clear()
            if rc_info != 0:
                dll.ADL2_Main_Control_Destroy(ctx)
                self._permanently_unavailable = True
                self.available = False
                return False

            integrated_candidates: list[int] = []
            other_amd_candidates: list[int] = []
            seen_bdf: set[tuple[int, int, int, str]] = set()
            for idx in range(count):
                info = arr[idx]
                if int(info.iVendorID) not in self._AMD_VENDOR_IDS:
                    continue
                name = info.strAdapterName.split(b"\x00", 1)[0].decode("latin-1", errors="ignore").strip()
                bdf_key = (int(info.iBusNumber), int(info.iDeviceNumber), int(info.iFunctionNumber), name.lower())
                if bdf_key in seen_bdf:
                    continue
                seen_bdf.add(bdf_key)
                (integrated_candidates if self._is_integrated_amd_adapter(name) else other_amd_candidates).append(int(info.iAdapterIndex))

            chosen_idx, use_soc = -1, False
            pm = _ADLPMLogDataOutput()
            for a_idx in integrated_candidates:
                ctypes.memset(ctypes.byref(pm), 0, ctypes.sizeof(pm))
                pm.size = ctypes.sizeof(pm)
                if int(dll.ADL2_New_QueryPMLogData_Get(ctx, a_idx, ctypes.byref(pm))) != 0:
                    continue
                s_cpu = pm.sensors[self._ADL_PMLOG_TEMPERATURE_CPU]
                s_soc = pm.sensors[self._ADL_PMLOG_TEMPERATURE_SOC]
                if (int(s_cpu.supported) != 0 and self._valid_temp_c(s_cpu.value) is not None) or (
                    int(s_soc.supported) != 0 and self._valid_temp_c(s_soc.value) is not None
                ):
                    chosen_idx, use_soc = a_idx, True
                    break

            if chosen_idx < 0:
                for a_idx in other_amd_candidates:
                    ctypes.memset(ctypes.byref(pm), 0, ctypes.sizeof(pm))
                    pm.size = ctypes.sizeof(pm)
                    if int(dll.ADL2_New_QueryPMLogData_Get(ctx, a_idx, ctypes.byref(pm))) != 0:
                        continue
                    s_cpu = pm.sensors[self._ADL_PMLOG_TEMPERATURE_CPU]
                    if int(s_cpu.supported) != 0 and self._valid_temp_c(s_cpu.value) is not None:
                        chosen_idx, use_soc = a_idx, False
                        break

            if chosen_idx < 0:
                dll.ADL2_Main_Control_Destroy(ctx)
                self._permanently_unavailable = True
                self.available = False
                return False

            self._dll, self._ctx, self._adapter_index, self._use_soc_fallback, self.available = dll, ctx, chosen_idx, use_soc, True
            return True
        except Exception:
            if ctx.value:
                try:
                    dll.ADL2_Main_Control_Destroy(ctx)
                except Exception:
                    pass
            self._alloc_bufs.clear()
            self._permanently_unavailable = True
            self.available = False
            return False

    def read_temp_c(self) -> int | None:
        if self._permanently_unavailable or not self._is_amd_cpu:
            return None
        if not self._ctx.value or self._dll is None or self._adapter_index < 0:
            if not self._open():
                return None
        try:
            pm = _ADLPMLogDataOutput()
            pm.size = ctypes.sizeof(pm)
            if int(self._dll.ADL2_New_QueryPMLogData_Get(self._ctx, self._adapter_index, ctypes.byref(pm))) != 0:
                self.shutdown()
                return None
            s_cpu = pm.sensors[self._ADL_PMLOG_TEMPERATURE_CPU]
            if int(s_cpu.supported) != 0:
                t_cpu = self._valid_temp_c(s_cpu.value)
                if t_cpu is not None:
                    return t_cpu
            if self._use_soc_fallback:
                s_soc = pm.sensors[self._ADL_PMLOG_TEMPERATURE_SOC]
                if int(s_soc.supported) != 0:
                    t_soc = self._valid_temp_c(s_soc.value)
                    if t_soc is not None:
                        return t_soc
            return None
        except Exception:
            self.shutdown()
            return None

    def shutdown(self) -> None:
        if self._ctx.value and self._dll is not None:
            try:
                self._dll.ADL2_Main_Control_Destroy(self._ctx)
            except Exception:
                pass
        self._ctx = ctypes.c_void_p(0)
        self._adapter_index = -1
        self._alloc_bufs.clear()
        self.available = False


class _CpuTempReader:
    """Anti-cheat-safe user-mode CPU temperature reader (SHM -> AMD atiadlxx.dll -> PDH Thermal Zone -> None)."""

    _FILE_MAP_READ = 0x0004
    _PDH_FMT_DOUBLE = 0x00000200
    _PDH_MORE_DATA = 0x800007D2

    _decode_c_str = staticmethod(_decode_c_str)
    _valid_cpu_temp_c = staticmethod(_valid_cpu_temp_c)
    parse_coretemp_shm = staticmethod(_parse_coretemp_shm_buf)
    parse_mahm_shm = staticmethod(_parse_mahm_shm_buf)
    parse_hwinfo_shm = staticmethod(_parse_hwinfo_shm_buf)

    def __init__(self, *, k32=None, cpu_vendor: str = "", cpu_raw_name: str = "", adl_dll_paths: tuple[str, ...] | None = None, adl_reader: _AmdAdlCpuTempReader | None = None) -> None:
        self._k32 = k32
        self._pdh = None
        self._pdh_query = ctypes.c_void_p(0)
        self._pdh_counter = ctypes.c_void_p(0)
        self.pdh_thermal_supported = False
        self.adl_reader = adl_reader if adl_reader is not None else _AmdAdlCpuTempReader(cpu_vendor=cpu_vendor, cpu_raw_name=cpu_raw_name, dll_paths=adl_dll_paths)
        self._init_pdh_thermal()

    def _init_pdh_thermal(self) -> None:
        self.pdh_thermal_supported = False
        if os.name != "nt":
            return
        try:
            pdh = ctypes.WinDLL("pdh", use_last_error=True)
            pdh.PdhOpenQueryW.argtypes = (wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p))
            pdh.PdhOpenQueryW.restype = ctypes.c_ulong
            pdh.PdhAddEnglishCounterW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p))
            pdh.PdhAddEnglishCounterW.restype = ctypes.c_ulong
            pdh.PdhCollectQueryData.argtypes = (ctypes.c_void_p,)
            pdh.PdhCollectQueryData.restype = ctypes.c_ulong
            pdh.PdhGetFormattedCounterArrayW.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)
            pdh.PdhGetFormattedCounterArrayW.restype = ctypes.c_ulong
            pdh.PdhCloseQuery.argtypes = (ctypes.c_void_p,)
            pdh.PdhCloseQuery.restype = ctypes.c_ulong
            q = ctypes.c_void_p(0)
            if int(pdh.PdhOpenQueryW(None, 0, ctypes.byref(q))) != 0 or not q.value:
                return
            c = ctypes.c_void_p(0)
            if int(pdh.PdhAddEnglishCounterW(q, r"\Thermal Zone Information(*)\High Precision Temperature", 0, ctypes.byref(c))) != 0 or not c.value:
                pdh.PdhCloseQuery(q)
                return
            self._pdh, self._pdh_query, self._pdh_counter, self.pdh_thermal_supported = pdh, q, c, True
        except Exception:
            self.pdh_thermal_supported = False

    def _read_shm_bytes(self, name: str, max_bytes: int = 2 * 1024 * 1024) -> bytes | None:
        if self._k32 is None or os.name != "nt":
            return None
        handle = self._k32.OpenFileMappingW(self._FILE_MAP_READ, False, name)
        if not handle:
            return None
        view = None
        try:
            view = self._k32.MapViewOfFile(handle, self._FILE_MAP_READ, 0, 0, 0)
            if not view:
                return None
            mbi = _MEMORY_BASIC_INFORMATION()
            if not self._k32.VirtualQuery(view, ctypes.byref(mbi), ctypes.sizeof(mbi)):
                return None
            copy_len = min(int(mbi.RegionSize), int(max_bytes))
            return ctypes.string_at(view, copy_len) if copy_len > 0 else None
        except Exception:
            return None
        finally:
            if view:
                try:
                    self._k32.UnmapViewOfFile(view)
                except Exception:
                    pass
            try:
                self._k32.CloseHandle(handle)
            except Exception:
                pass

    def _read_pdh_cpu_temp_c(self) -> int | None:
        if not self.pdh_thermal_supported or self._pdh is None or not self._pdh_query.value or not self._pdh_counter.value:
            return None
        try:
            if int(self._pdh.PdhCollectQueryData(self._pdh_query)) != 0:
                return None
            buf_size, item_cnt = wintypes.DWORD(0), wintypes.DWORD(0)
            rc = int(self._pdh.PdhGetFormattedCounterArrayW(self._pdh_counter, self._PDH_FMT_DOUBLE, ctypes.byref(buf_size), ctypes.byref(item_cnt), None))
            if rc != self._PDH_MORE_DATA or buf_size.value <= 0 or item_cnt.value <= 0:
                return None
            raw_buf = (ctypes.c_byte * buf_size.value)()
            if int(self._pdh.PdhGetFormattedCounterArrayW(self._pdh_counter, self._PDH_FMT_DOUBLE, ctypes.byref(buf_size), ctypes.byref(item_cnt), ctypes.byref(raw_buf))) != 0:
                return None
            items = ctypes.cast(raw_buf, ctypes.POINTER(_PDH_FMT_COUNTERVALUE_ITEM_W))
            valid: list[float] = []
            for idx in range(int(item_cnt.value)):
                item = items[idx]
                if int(item.FmtValue.CStatus) != 0:
                    continue
                val_dk = float(item.FmtValue.value.doubleValue)
                if abs(val_dk - 2900.0) < 0.5:  # UEFI ACPI dummy stub 0x0B54
                    continue
                temp_c = (val_dk / 10.0) - 273.15
                if 15.0 <= temp_c <= 115.0:
                    valid.append(temp_c)
            return _valid_cpu_temp_c(max(valid)) if valid else None
        except Exception:
            return None

    def read_temp_c(self) -> int | None:
        if os.name != "nt":
            return None
        for hw_name in (r"Global\HWiNFO_SENS_SM2", r"Local\HWiNFO_SENS_SM2"):
            buf = self._read_shm_bytes(hw_name, max_bytes=2 * 1024 * 1024)
            if buf is not None:
                t_hw = _parse_hwinfo_shm_buf(buf)
                if t_hw is not None:
                    return t_hw
        buf = self._read_shm_bytes("CoreTempMappingObjectEx", max_bytes=16384)
        if buf is not None:
            t_ct = _parse_coretemp_shm_buf(buf)
            if t_ct is not None:
                return t_ct
        buf = self._read_shm_bytes("MAHMSharedMemory", max_bytes=2 * 1024 * 1024)
        if buf is not None:
            t_ab = _parse_mahm_shm_buf(buf)
            if t_ab is not None:
                return t_ab
        t_adl = self.adl_reader.read_temp_c()
        if t_adl is not None:
            return t_adl
        return self._read_pdh_cpu_temp_c() if self.pdh_thermal_supported else None

    def shutdown(self) -> None:
        self.adl_reader.shutdown()
        if self._pdh is not None and self._pdh_query and self._pdh_query.value:
            try:
                self._pdh.PdhCloseQuery(self._pdh_query)
            except Exception:
                pass
        self._pdh_query = ctypes.c_void_p(0)
        self._pdh_counter = ctypes.c_void_p(0)
        self.pdh_thermal_supported = False


class _AmdAdlGpuReader:
    """User-mode AMD Radeon GPU utilization, temperature & VRAM usage reader via atiadlxx.dll (ADL2)."""

    _AMD_VENDOR_IDS = (1002, 0x1002)
    _ADL_PMLOG_INFO_ACTIVITY_GFX = 19
    _ADL_TEMP_PRIORITY = (9, 28, 29)  # EDGE, GFX, SOC

    def __init__(
        self,
        *,
        target_name: str = "",
        is_integrated: bool = False,
        dll_paths: tuple[str, ...] | None = None,
        dll_loader=None,
    ) -> None:
        self._target_name = " ".join(str(target_name or "").lower().split())
        self._is_integrated = bool(is_integrated)
        self._dll_paths = tuple(dll_paths) if dll_paths is not None else (r"C:\Windows\System32\atiadlxx.dll",)
        self._dll_loader = dll_loader
        self._dll = None
        self._ctx = ctypes.c_void_p(0)
        self._adapter_index = -1
        self._has_vram_usage_fn = False
        self._alloc_bufs: list = []
        self._alloc_cb = _ADL_ALLOC_CALLBACK(self._alloc_mem)
        self._permanently_unavailable = os.name != "nt" and dll_loader is None
        self.available = False
        if not self._permanently_unavailable:
            self._open()

    def _alloc_mem(self, size: int) -> int:
        buf = ctypes.create_string_buffer(max(1, int(size)))
        self._alloc_bufs.append(buf)
        return ctypes.addressof(buf)

    def _load_dll(self):
        loader = self._dll_loader if callable(self._dll_loader) else ctypes.CDLL
        for cand in self._dll_paths:
            if not cand:
                continue
            try:
                return loader(cand)
            except OSError:
                continue
        return None

    def _open(self) -> bool:
        if self._permanently_unavailable:
            return False
        if self._ctx.value and self._dll is not None and self._adapter_index >= 0:
            self.available = True
            return True
        dll = self._load_dll()
        if dll is None:
            self._permanently_unavailable = True
            self.available = False
            return False
        ctx = ctypes.c_void_p(0)
        try:
            if isinstance(dll, ctypes.CDLL):
                dll.ADL2_Main_Control_Create.argtypes = (_ADL_ALLOC_CALLBACK, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
                dll.ADL2_Main_Control_Create.restype = ctypes.c_int
                dll.ADL2_Main_Control_Destroy.argtypes = (ctypes.c_void_p,)
                dll.ADL2_Main_Control_Destroy.restype = ctypes.c_int
                dll.ADL2_Adapter_NumberOfAdapters_Get.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))
                dll.ADL2_Adapter_NumberOfAdapters_Get.restype = ctypes.c_int
                dll.ADL2_Adapter_AdapterInfo_Get.argtypes = (ctypes.c_void_p, ctypes.POINTER(_ADLAdapterInfo), ctypes.c_int)
                dll.ADL2_Adapter_AdapterInfo_Get.restype = ctypes.c_int
                dll.ADL2_New_QueryPMLogData_Get.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(_ADLPMLogDataOutput))
                dll.ADL2_New_QueryPMLogData_Get.restype = ctypes.c_int
                vram_fn = getattr(dll, "ADL2_Adapter_VRAMUsage_Get", None)
                if vram_fn is not None:
                    vram_fn.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int))
                    vram_fn.restype = ctypes.c_int

            if int(dll.ADL2_Main_Control_Create(self._alloc_cb, 1, ctypes.byref(ctx))) != 0 or not ctx.value:
                self._alloc_bufs.clear()
                self._permanently_unavailable = True
                self.available = False
                return False

            num_adapters = ctypes.c_int(0)
            if int(dll.ADL2_Adapter_NumberOfAdapters_Get(ctx, ctypes.byref(num_adapters))) != 0 or num_adapters.value <= 0:
                dll.ADL2_Main_Control_Destroy(ctx)
                self._alloc_bufs.clear()
                self._permanently_unavailable = True
                self.available = False
                return False

            count = min(int(num_adapters.value), 64)
            arr = (_ADLAdapterInfo * count)()
            rc_info = int(dll.ADL2_Adapter_AdapterInfo_Get(ctx, arr, ctypes.sizeof(arr)))
            self._alloc_bufs.clear()
            if rc_info != 0:
                dll.ADL2_Main_Control_Destroy(ctx)
                self._permanently_unavailable = True
                self.available = False
                return False

            tier_exact: list[int] = []
            tier_role: list[int] = []
            tier_other: list[int] = []
            seen_bdf: set[tuple[int, int, int, str]] = set()
            for idx in range(count):
                info = arr[idx]
                if int(info.iVendorID) not in self._AMD_VENDOR_IDS:
                    continue
                name = info.strAdapterName.split(b"\x00", 1)[0].decode("latin-1", errors="ignore").strip()
                norm = " ".join(name.lower().split())
                bdf = (int(info.iBusNumber), int(info.iDeviceNumber), int(info.iFunctionNumber), norm)
                if bdf in seen_bdf:
                    continue
                seen_bdf.add(bdf)
                a_idx = int(info.iAdapterIndex)
                if self._target_name and (self._target_name == norm or self._target_name in norm or norm in self._target_name):
                    tier_exact.append(a_idx)
                elif _AmdAdlCpuTempReader._is_integrated_amd_adapter(name) == self._is_integrated:
                    tier_role.append(a_idx)
                else:
                    tier_other.append(a_idx)

            chosen_idx = -1
            pm = _ADLPMLogDataOutput()
            for a_idx in (*tier_exact, *tier_role, *tier_other):
                ctypes.memset(ctypes.byref(pm), 0, ctypes.sizeof(pm))
                pm.size = ctypes.sizeof(pm)
                if int(dll.ADL2_New_QueryPMLogData_Get(ctx, a_idx, ctypes.byref(pm))) == 0:
                    chosen_idx = a_idx
                    break

            if chosen_idx < 0:
                dll.ADL2_Main_Control_Destroy(ctx)
                self._permanently_unavailable = True
                self.available = False
                return False

            self._dll = dll
            self._ctx = ctx
            self._adapter_index = chosen_idx
            self._has_vram_usage_fn = getattr(dll, "ADL2_Adapter_VRAMUsage_Get", None) is not None
            self.available = True
            return True
        except Exception:
            if ctx.value:
                try:
                    dll.ADL2_Main_Control_Destroy(ctx)
                except Exception:
                    pass
            self._alloc_bufs.clear()
            self._permanently_unavailable = True
            self.available = False
            return False

    def read(self) -> tuple[float, int | None, float | None]:
        if not self.available or not self._ctx.value or self._dll is None or self._adapter_index < 0:
            return (0.0, None, None)
        gpu_util = 0.0
        temp_c: int | None = None
        vram_mb: float | None = None
        try:
            pm = _ADLPMLogDataOutput()
            pm.size = ctypes.sizeof(pm)
            if int(self._dll.ADL2_New_QueryPMLogData_Get(self._ctx, self._adapter_index, ctypes.byref(pm))) == 0:
                s_act = pm.sensors[self._ADL_PMLOG_INFO_ACTIVITY_GFX]
                if int(s_act.supported) != 0:
                    gpu_util = max(0.0, min(100.0, float(s_act.value)))
                for tid in self._ADL_TEMP_PRIORITY:
                    s_t = pm.sensors[tid]
                    if int(s_t.supported) != 0:
                        iv = int(s_t.value)
                        if 15 <= iv <= 115:
                            temp_c = iv
                            break
            if self._has_vram_usage_fn:
                raw_vram = ctypes.c_int(-1)
                if int(self._dll.ADL2_Adapter_VRAMUsage_Get(self._ctx, self._adapter_index, ctypes.byref(raw_vram))) == 0:
                    if int(raw_vram.value) >= 0:
                        vram_mb = float(raw_vram.value)
        except Exception:
            pass
        return (round(gpu_util, 1), temp_c, vram_mb)

    def shutdown(self) -> None:
        if self._ctx.value and self._dll is not None:
            try:
                self._dll.ADL2_Main_Control_Destroy(self._ctx)
            except Exception:
                pass
        self._ctx = ctypes.c_void_p(0)
        self._adapter_index = -1
        self._alloc_bufs.clear()
        self.available = False


def _probe_dxgi_adapters_live() -> tuple[list[dict[str, object]], dict[int, int]]:
    """Enumerate hardware DXGI 1.4 adapters safely; returns (descriptors, index->adapter3_ptr)."""
    if os.name != "nt":
        return ([], {})
    dxgi = ctypes.WinDLL("dxgi")
    dxgi.CreateDXGIFactory1.argtypes = (ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
    dxgi.CreateDXGIFactory1.restype = ctypes.c_long
    factory_ptr = ctypes.c_void_p(0)
    hr = int(dxgi.CreateDXGIFactory1(ctypes.byref(_IID_IDXGIFactory1), ctypes.byref(factory_ptr)))
    if hr < 0 or not factory_ptr.value:
        return ([], {})

    adapters: list[dict[str, object]] = []
    raw_ptrs: list[int] = []
    adapter3_map: dict[int, int] = {}
    try:
        enum_fn = _com_vtable_fn(int(factory_ptr.value), 12, _DXGI_ENUM_ADAPTERS1)
        idx = 0
        while idx < 32:
            ad_ptr = ctypes.c_void_p(0)
            eh = int(enum_fn(int(factory_ptr.value), idx, ctypes.byref(ad_ptr)))
            if eh < 0 or not ad_ptr.value:
                break
            ptr_i = int(ad_ptr.value)
            raw_ptrs.append(ptr_i)
            try:
                desc = _DXGI_ADAPTER_DESC1()
                gd_fn = _com_vtable_fn(ptr_i, 10, _DXGI_GET_DESC1)
                if int(gd_fn(ptr_i, ctypes.byref(desc))) >= 0:
                    ad3_ptr = ctypes.c_void_p(0)
                    qi_fn = _com_vtable_fn(ptr_i, 0, _COM_QUERY_INTERFACE)
                    if int(qi_fn(ptr_i, ctypes.byref(_IID_IDXGIAdapter3), ctypes.byref(ad3_ptr))) >= 0 and ad3_ptr.value:
                        adapter3_map[idx] = int(ad3_ptr.value)
                    adapters.append({
                        "index": idx,
                        "description": str(desc.Description or "").strip(),
                        "vendor_id": int(desc.VendorId),
                        "device_id": int(desc.DeviceId),
                        "dedicated_vram_bytes": int(desc.DedicatedVideoMemory),
                        "shared_mem_bytes": int(desc.SharedSystemMemory),
                        "luid_low": int(desc.AdapterLuid.LowPart) & 0xFFFFFFFF,
                        "luid_high": int(desc.AdapterLuid.HighPart) & 0xFFFFFFFF,
                        "flags": int(desc.Flags),
                    })
            except Exception:
                pass
            idx += 1
    finally:
        for p_i in raw_ptrs:
            _com_release(p_i)
        _com_release(int(factory_ptr.value))
    return (adapters, adapter3_map)


def _open_pdh_gpu_query(pdh_dll_loader=None):
    """Open PDH GPU Engine / Adapter Memory counters safely; returns (pdh, q, c_util, c_ded, c_shr)."""
    zero = ctypes.c_void_p(0)
    if os.name != "nt" and pdh_dll_loader is None:
        return (None, zero, zero, zero, zero)
    try:
        pdh = pdh_dll_loader("pdh") if callable(pdh_dll_loader) else ctypes.WinDLL("pdh", use_last_error=True)
        if isinstance(pdh, ctypes.WinDLL):
            pdh.PdhOpenQueryW.argtypes = (wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p))
            pdh.PdhOpenQueryW.restype = ctypes.c_ulong
            pdh.PdhAddEnglishCounterW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p))
            pdh.PdhAddEnglishCounterW.restype = ctypes.c_ulong
            pdh.PdhCollectQueryData.argtypes = (ctypes.c_void_p,)
            pdh.PdhCollectQueryData.restype = ctypes.c_ulong
            pdh.PdhGetFormattedCounterArrayW.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)
            pdh.PdhGetFormattedCounterArrayW.restype = ctypes.c_ulong
            pdh.PdhCloseQuery.argtypes = (ctypes.c_void_p,)
            pdh.PdhCloseQuery.restype = ctypes.c_ulong
        q = ctypes.c_void_p(0)
        if int(pdh.PdhOpenQueryW(None, 0, ctypes.byref(q))) != 0 or not q.value:
            return (None, zero, zero, zero, zero)
        c_util, c_ded, c_shr = ctypes.c_void_p(0), ctypes.c_void_p(0), ctypes.c_void_p(0)
        ok_any = False
        for path, slot in (
            (r"\GPU Engine(*engtype_3D)\Utilization Percentage", c_util),
            (r"\GPU Adapter Memory(*)\Dedicated Usage", c_ded),
            (r"\GPU Adapter Memory(*)\Shared Usage", c_shr),
        ):
            if int(pdh.PdhAddEnglishCounterW(q, path, 0, ctypes.byref(slot))) == 0 and slot.value:
                ok_any = True
            else:
                slot.value = 0
        if not ok_any:
            pdh.PdhCloseQuery(q)
            return (None, zero, zero, zero, zero)
        try:
            pdh.PdhCollectQueryData(q)
        except Exception:
            pass
        return (pdh, q, c_util, c_ded, c_shr)
    except Exception:
        return (None, zero, zero, zero, zero)


def _read_pdh_gpu_counter_sum(pdh, counter_handle: ctypes.c_void_p, luid_tag: str) -> float | None:
    if pdh is None or not counter_handle.value:
        return None
    try:
        buf_size, item_cnt = wintypes.DWORD(0), wintypes.DWORD(0)
        rc = int(pdh.PdhGetFormattedCounterArrayW(counter_handle, 0x00000200, ctypes.byref(buf_size), ctypes.byref(item_cnt), None))
        if rc != 0x800007D2 or buf_size.value <= 0 or item_cnt.value <= 0:
            return None
        raw_buf = (ctypes.c_byte * buf_size.value)()
        if int(pdh.PdhGetFormattedCounterArrayW(counter_handle, 0x00000200, ctypes.byref(buf_size), ctypes.byref(item_cnt), ctypes.byref(raw_buf))) != 0:
            return None
        items = ctypes.cast(raw_buf, ctypes.POINTER(_PDH_FMT_COUNTERVALUE_ITEM_W))
        total, matched = 0.0, False
        for idx in range(int(item_cnt.value)):
            item = items[idx]
            if int(item.FmtValue.CStatus) != 0:
                continue
            if luid_tag and luid_tag not in str(item.szName or "").lower():
                continue
            val = float(item.FmtValue.value.doubleValue)
            if math.isfinite(val) and val >= 0.0:
                total += val
                matched = True
        return total if matched else None
    except Exception:
        return None


class _DxgiUniversalGpuReader:
    """Stage 2 universal GPU telemetry reader (DXGI 1.4 + AMD ADL2 + Intel/Generic PDH)."""

    def __init__(self, *, adl_dll_paths: tuple[str, ...] | None = None, adl_dll_loader=None, dxgi_probe_fn=None, pdh_dll_loader=None) -> None:
        self._adl_dll_paths = adl_dll_paths
        self._adl_dll_loader = adl_dll_loader
        self._dxgi_probe_fn = dxgi_probe_fn
        self._pdh_dll_loader = pdh_dll_loader
        self._adapter3_ptr: int = 0
        self._custom_vmem_fn = None
        self._amd_reader: _AmdAdlGpuReader | None = None
        self._pdh = None
        self._pdh_query = ctypes.c_void_p(0)
        self._pdh_c_util = ctypes.c_void_p(0)
        self._pdh_c_ded = ctypes.c_void_p(0)
        self._pdh_c_shr = ctypes.c_void_p(0)
        self._luid_tag: str = ""
        self.available: bool = False
        self.gpu_name = self.gpu_raw_name = self.gpu_backend = ""
        self.vendor_id = self.dedicated_vram_bytes = self.shared_mem_bytes = 0
        self.is_integrated: bool = False
        self._init_adapter()

    def _init_pdh_gpu(self) -> None:
        self._pdh, self._pdh_query, self._pdh_c_util, self._pdh_c_ded, self._pdh_c_shr = _open_pdh_gpu_query(self._pdh_dll_loader)

    def _init_adapter(self) -> None:
        adapters: list[dict[str, object]] = []
        adapter3_map: dict[int, int] = {}
        try:
            if callable(self._dxgi_probe_fn):
                res = self._dxgi_probe_fn()
                if isinstance(res, tuple) and len(res) == 2:
                    adapters, adapter3_map = list(res[0]), dict(res[1])
                elif isinstance(res, list):
                    adapters = list(res)
            else:
                adapters, adapter3_map = _probe_dxgi_adapters_live()
        except Exception:
            adapters, adapter3_map = [], {}

        winner = _select_primary_dxgi_adapter(adapters)
        if winner is None:
            for p_i in adapter3_map.values():
                _com_release(p_i)
            self.available = False
            return

        win_idx = int(winner.get("index", -1))
        for idx, p_i in adapter3_map.items():
            if idx == win_idx:
                self._adapter3_ptr = p_i
            else:
                _com_release(p_i)

        self._custom_vmem_fn = winner.get("query_vmem_fn") if callable(winner.get("query_vmem_fn")) else None
        self.gpu_raw_name = str(winner.get("description") or "").strip()
        self.gpu_name = _shorten_gpu_name(self.gpu_raw_name)
        self.vendor_id = int(winner.get("vendor_id", 0) or 0)
        self.dedicated_vram_bytes = max(0, int(winner.get("dedicated_vram_bytes", 0) or 0))
        self.shared_mem_bytes = max(0, int(winner.get("shared_mem_bytes", 0) or 0))
        self.is_integrated = self.dedicated_vram_bytes < (1024 ** 3)
        luid_low = int(winner.get("luid_low", 0) or 0) & 0xFFFFFFFF
        luid_high = int(winner.get("luid_high", 0) or 0) & 0xFFFFFFFF
        self._luid_tag = f"luid_0x{luid_high:08x}_0x{luid_low:08x}" if (luid_low or luid_high) else ""

        if self.vendor_id == 0x1002:
            adl = _AmdAdlGpuReader(
                target_name=self.gpu_raw_name,
                is_integrated=self.is_integrated,
                dll_paths=self._adl_dll_paths,
                dll_loader=self._adl_dll_loader,
            )
            if adl.available:
                self._amd_reader = adl
                self.gpu_backend = "adl2"
            else:
                adl.shutdown()
                self.gpu_backend = "dxgi"
                self._init_pdh_gpu()
        else:
            self.gpu_backend = "dxgi"
            self._init_pdh_gpu()
        self.available = True

    def _query_vmem_segment(self, segment_group: int) -> tuple[int, int]:
        if callable(self._custom_vmem_fn):
            try:
                used_b, budget_b = self._custom_vmem_fn(int(segment_group))
                return (max(0, int(used_b)), max(0, int(budget_b)))
            except Exception:
                return (0, 0)
        if not self._adapter3_ptr:
            return (0, 0)
        try:
            info = _DXGI_QUERY_VIDEO_MEMORY_INFO()
            hr = int(_com_vtable_fn(self._adapter3_ptr, 14, _DXGI_QUERY_VMEM)(self._adapter3_ptr, 0, int(segment_group), ctypes.byref(info)))
            if hr >= 0:
                return (int(info.CurrentUsage), int(info.Budget))
        except Exception:
            pass
        return (0, 0)

    def _read_pdh_metrics(self) -> tuple[float | None, float | None, float | None]:
        if self._pdh is None or not self._pdh_query.value:
            return (None, None, None)
        try:
            if int(self._pdh.PdhCollectQueryData(self._pdh_query)) != 0:
                return (None, None, None)
        except Exception:
            return (None, None, None)
        util_sum = _read_pdh_gpu_counter_sum(self._pdh, self._pdh_c_util, self._luid_tag)
        ded_bytes = _read_pdh_gpu_counter_sum(self._pdh, self._pdh_c_ded, self._luid_tag)
        shr_bytes = _read_pdh_gpu_counter_sum(self._pdh, self._pdh_c_shr, self._luid_tag)
        util_pct = max(0.0, min(100.0, util_sum)) if util_sum is not None else None
        ded_mb = (ded_bytes / (1024.0 * 1024.0)) if ded_bytes is not None else None
        shr_mb = (shr_bytes / (1024.0 * 1024.0)) if shr_bytes is not None else None
        return (util_pct, ded_mb, shr_mb)

    def sample(self) -> dict[str, object]:
        if not self.available:
            return {"gpu_name": "", "gpu_util_percent": 0.0, "gpu_temp_c": None, "gpu_vram_used_mb": 0.0, "gpu_vram_total_mb": 0.0, "gpu_backend": "", "gpu_is_integrated": False, "gpu_telemetry_available": False}
        ded_mb = float(self.dedicated_vram_bytes) / (1024.0 * 1024.0)
        shr_mb = float(self.shared_mem_bytes) / (1024.0 * 1024.0)
        loc_used_b, loc_budget_b = self._query_vmem_segment(0)
        loc_used_mb, loc_budget_mb = float(loc_used_b) / (1024.0 * 1024.0), float(loc_budget_b) / (1024.0 * 1024.0)
        non_used_mb = non_budget_mb = 0.0
        if self.is_integrated:
            non_used_b, non_budget_b = self._query_vmem_segment(1)
            non_used_mb, non_budget_mb = float(non_used_b) / (1024.0 * 1024.0), float(non_budget_b) / (1024.0 * 1024.0)
        gpu_util, gpu_temp, vram_used_mb, vram_total_mb = 0.0, None, 0.0, 0.0
        if self.gpu_backend == "adl2" and self._amd_reader is not None:
            gpu_util, gpu_temp, adl_vram_mb = self._amd_reader.read()
            vram_used_mb = adl_vram_mb if adl_vram_mb is not None else loc_used_mb
            if not self.is_integrated:
                vram_total_mb = ded_mb if ded_mb > 0.0 else loc_budget_mb
            else:
                vram_total_mb = loc_budget_mb if loc_budget_mb >= 1024.0 else (shr_mb if shr_mb > 0.0 else ded_mb)
        else:
            pdh_util, pdh_ded_mb, pdh_shr_mb = self._read_pdh_metrics()
            gpu_util = float(pdh_util) if pdh_util is not None else 0.0
            if not self.is_integrated:
                vram_total_mb = ded_mb if ded_mb > 0.0 else loc_budget_mb
                vram_used_mb = pdh_ded_mb if pdh_ded_mb is not None else loc_used_mb
            else:
                vram_used_mb = (float(pdh_ded_mb or 0.0) + float(pdh_shr_mb or 0.0)) if (pdh_ded_mb is not None or pdh_shr_mb is not None) else (loc_used_mb + non_used_mb)
                dxgi_budget = loc_budget_mb if loc_budget_mb >= 1024.0 else (non_budget_mb if non_budget_mb >= 1024.0 else shr_mb)
                vram_total_mb = dxgi_budget if dxgi_budget > 0.0 else ded_mb

        return {
            "gpu_name": self.gpu_name,
            "gpu_util_percent": round(max(0.0, min(100.0, float(gpu_util))), 1),
            "gpu_temp_c": gpu_temp,
            "gpu_vram_used_mb": round(max(0.0, float(vram_used_mb)), 1),
            "gpu_vram_total_mb": round(max(0.0, float(vram_total_mb)), 1),
            "gpu_backend": self.gpu_backend,
            "gpu_is_integrated": bool(self.is_integrated),
            "gpu_telemetry_available": bool(vram_total_mb > 0.0 or bool(self.gpu_name)),
        }

    def shutdown(self) -> None:
        if self._amd_reader is not None:
            self._amd_reader.shutdown()
            self._amd_reader = None
        if self._pdh is not None and self._pdh_query and self._pdh_query.value:
            try:
                self._pdh.PdhCloseQuery(self._pdh_query)
            except Exception:
                pass
        self._pdh_query = ctypes.c_void_p(0)
        self._pdh_c_util = ctypes.c_void_p(0)
        self._pdh_c_ded = ctypes.c_void_p(0)
        self._pdh_c_shr = ctypes.c_void_p(0)
        if self._adapter3_ptr:
            _com_release(self._adapter3_ptr)
            self._adapter3_ptr = 0
        self.available = False


class _PcHardwareSampler:
    """Zero-dependency ctypes sampler for whole-PC CPU/GHz/°C, RAM, and universal GPU (NVML -> DXGI/ADL2/PDH)."""

    _PROCESSOR_INFORMATION = 11
    _NVML_TEMPERATURE_GPU = 0
    _FILE_MAP_READ = 0x0004
    _PDH_FMT_DOUBLE = 0x00000200
    _PDH_MORE_DATA = 0x800007D2
    _PDH_CSTATUS_NO_OBJECT = 0xC0000BC8

    def __init__(
        self,
        *,
        nvml_paths: tuple[str, ...] | None = None,
        adl_dll_paths: tuple[str, ...] | None = None,
        enable_dxgi_fallback: bool = True,
        dxgi_gpu_reader: _DxgiUniversalGpuReader | None = None,
    ) -> None:
        self._k32 = None
        self._powrprof = None
        self._cpu_count: int = max(1, int(os.cpu_count() or 1))
        self._last_sys_times: tuple[int, int, int] | None = None
        self._smoothed_pc_cpu: float = 0.0
        self._nvml_paths: tuple[str, ...] | None = tuple(nvml_paths) if nvml_paths is not None else None
        self._adl_dll_paths: tuple[str, ...] | None = tuple(adl_dll_paths) if adl_dll_paths is not None else None
        self._enable_dxgi_fallback: bool = bool(enable_dxgi_fallback)
        self._nvml_init_failed_permanently: bool = os.name != "nt"
        self._nvml = None
        self._nvml_inited: bool = False
        self._nvml_handle = None
        self.nvml_available: bool = False
        self.gpu_telemetry_available: bool = False
        self.gpu_backend: str = ""
        self.gpu_is_integrated: bool = False
        self.gpu_name: str = ""
        self._dxgi_gpu_reader: _DxgiUniversalGpuReader | None = dxgi_gpu_reader
        self._cpu_raw_name, self._cpu_vendor = _read_cpu_registry_info()
        self.cpu_name: str = _shorten_cpu_brand(self._cpu_raw_name)

        if os.name == "nt":
            try:
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.GlobalMemoryStatusEx.argtypes = (ctypes.POINTER(_MEMORYSTATUSEX),)
                k32.GlobalMemoryStatusEx.restype = wintypes.BOOL
                k32.GetSystemTimes.argtypes = (
                    ctypes.POINTER(_FILETIME),
                    ctypes.POINTER(_FILETIME),
                    ctypes.POINTER(_FILETIME),
                )
                k32.GetSystemTimes.restype = wintypes.BOOL
                k32.OpenFileMappingW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
                k32.OpenFileMappingW.restype = wintypes.HANDLE
                k32.MapViewOfFile.argtypes = (
                    wintypes.HANDLE,
                    wintypes.DWORD,
                    wintypes.DWORD,
                    wintypes.DWORD,
                    ctypes.c_size_t,
                )
                k32.MapViewOfFile.restype = ctypes.c_void_p
                k32.UnmapViewOfFile.argtypes = (ctypes.c_void_p,)
                k32.UnmapViewOfFile.restype = wintypes.BOOL
                k32.CloseHandle.argtypes = (wintypes.HANDLE,)
                k32.CloseHandle.restype = wintypes.BOOL
                k32.VirtualQuery.argtypes = (
                    ctypes.c_void_p,
                    ctypes.POINTER(_MEMORY_BASIC_INFORMATION),
                    ctypes.c_size_t,
                )
                k32.VirtualQuery.restype = ctypes.c_size_t
                self._k32 = k32
                self._last_sys_times = self._read_system_times()
            except Exception:
                self._k32 = None

            try:
                pp = ctypes.WinDLL("powrprof", use_last_error=True)
                pp.CallNtPowerInformation.argtypes = (
                    ctypes.c_int,
                    ctypes.c_void_p,
                    wintypes.ULONG,
                    ctypes.c_void_p,
                    wintypes.ULONG,
                )
                pp.CallNtPowerInformation.restype = ctypes.c_long
                self._powrprof = pp
            except Exception:
                self._powrprof = None

            self._init_nvml(nvml_paths)
            if not self.nvml_available and self._enable_dxgi_fallback:
                self._ensure_dxgi_fallback()
        elif self._dxgi_gpu_reader is not None and self._dxgi_gpu_reader.available:
            self.gpu_name = self._dxgi_gpu_reader.gpu_name
            self.gpu_backend = self._dxgi_gpu_reader.gpu_backend
            self.gpu_is_integrated = self._dxgi_gpu_reader.is_integrated
            self.gpu_telemetry_available = True

        self._cpu_temp_reader = _CpuTempReader(
            k32=self._k32,
            cpu_vendor=self._cpu_vendor,
            cpu_raw_name=self._cpu_raw_name,
            adl_dll_paths=adl_dll_paths,
        )

    def _ensure_dxgi_fallback(self) -> None:
        if not self._enable_dxgi_fallback:
            return
        if self._dxgi_gpu_reader is None:
            self._dxgi_gpu_reader = _DxgiUniversalGpuReader(adl_dll_paths=self._adl_dll_paths)
        if self._dxgi_gpu_reader.available:
            self.gpu_name = self._dxgi_gpu_reader.gpu_name
            self.gpu_backend = self._dxgi_gpu_reader.gpu_backend
            self.gpu_is_integrated = bool(self._dxgi_gpu_reader.is_integrated)
            self.gpu_telemetry_available = True

    @property
    def _pdh_thermal_supported(self) -> bool:
        return bool(self._cpu_temp_reader.pdh_thermal_supported)

    @staticmethod
    def _decode_c_str(raw: bytes) -> str:
        return _CpuTempReader._decode_c_str(raw)

    @staticmethod
    def _valid_cpu_temp_c(val: float) -> int | None:
        return _CpuTempReader._valid_cpu_temp_c(val)

    @classmethod
    def _parse_coretemp_shm(cls, buf: bytes) -> int | None:
        return _CpuTempReader.parse_coretemp_shm(buf)

    @classmethod
    def _parse_mahm_shm(cls, buf: bytes) -> int | None:
        return _CpuTempReader.parse_mahm_shm(buf)

    @classmethod
    def _parse_hwinfo_shm(cls, buf: bytes) -> int | None:
        return _CpuTempReader.parse_hwinfo_shm(buf)

    def _read_shm_bytes(self, name: str, max_bytes: int = 2 * 1024 * 1024) -> bytes | None:
        return self._cpu_temp_reader._read_shm_bytes(name, max_bytes=max_bytes)

    def _read_pdh_cpu_temp_c(self) -> int | None:
        return self._cpu_temp_reader._read_pdh_cpu_temp_c()

    def _read_cpu_temp_c(self) -> int | None:
        return self._cpu_temp_reader.read_temp_c()

    def _init_nvml(self, nvml_paths: tuple[str, ...] | None = None) -> None:
        if nvml_paths is None:
            prog64 = os.environ.get("ProgramW6432") or r"C:\Program Files"
            candidates: tuple[str, ...] = (
                "nvml.dll",
                r"C:\Windows\System32\nvml.dll",
                os.path.join(prog64, "NVIDIA Corporation", "NVSMI", "nvml.dll"),
            )
        else:
            candidates = tuple(nvml_paths)
        for cand in candidates:
            if not cand:
                continue
            try:
                lib = ctypes.WinDLL(cand)
            except OSError:
                continue
            try:
                lib.nvmlInit_v2.argtypes = ()
                lib.nvmlInit_v2.restype = ctypes.c_int
                lib.nvmlShutdown.argtypes = ()
                lib.nvmlShutdown.restype = ctypes.c_int
                lib.nvmlDeviceGetHandleByIndex_v2.argtypes = (ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
                lib.nvmlDeviceGetHandleByIndex_v2.restype = ctypes.c_int
                lib.nvmlDeviceGetName.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint)
                lib.nvmlDeviceGetName.restype = ctypes.c_int
                lib.nvmlDeviceGetUtilizationRates.argtypes = (ctypes.c_void_p, ctypes.POINTER(_NVML_UTILIZATION))
                lib.nvmlDeviceGetUtilizationRates.restype = ctypes.c_int
                lib.nvmlDeviceGetTemperature.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint))
                lib.nvmlDeviceGetTemperature.restype = ctypes.c_int
                lib.nvmlDeviceGetMemoryInfo.argtypes = (ctypes.c_void_p, ctypes.POINTER(_NVML_MEMORY))
                lib.nvmlDeviceGetMemoryInfo.restype = ctypes.c_int

                if lib.nvmlInit_v2() != 0:
                    continue
                self._nvml = lib
                self._nvml_inited = True
                handle = ctypes.c_void_p()
                if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0 or not handle.value:
                    self.shutdown()
                    continue
                self._nvml_handle = handle
                name_buf = ctypes.create_string_buffer(96)
                if lib.nvmlDeviceGetName(handle, name_buf, len(name_buf)) == 0:
                    raw_name = name_buf.value.decode("utf-8", errors="replace")
                    self.gpu_name = _shorten_gpu_name(raw_name)
                self.nvml_available = True
                self._nvml_init_failed_permanently = False
                return
            except Exception:
                self.shutdown()
        self._nvml_init_failed_permanently = True

    def _read_system_times(self) -> tuple[int, int, int] | None:
        if self._k32 is None:
            return None
        try:
            i_ft, k_ft, u_ft = _FILETIME(), _FILETIME(), _FILETIME()
            if not self._k32.GetSystemTimes(ctypes.byref(i_ft), ctypes.byref(k_ft), ctypes.byref(u_ft)):
                return None
            idle = (int(i_ft.dwHighDateTime) << 32) | int(i_ft.dwLowDateTime)
            kern = (int(k_ft.dwHighDateTime) << 32) | int(k_ft.dwLowDateTime)
            user = (int(u_ft.dwHighDateTime) << 32) | int(u_ft.dwLowDateTime)
            return (idle, kern, user)
        except Exception:
            return None

    def _read_cpu_ghz(self) -> float | None:
        if self._powrprof is None:
            return None
        try:
            arr_type = _PROCESSOR_POWER_INFORMATION * self._cpu_count
            buf = arr_type()
            status = self._powrprof.CallNtPowerInformation(
                self._PROCESSOR_INFORMATION,
                None,
                0,
                ctypes.byref(buf),
                ctypes.sizeof(buf),
            )
            if status != 0:
                return None
            cur_vals = [int(item.CurrentMhz) for item in buf if int(item.CurrentMhz) > 0]
            if cur_vals:
                return round((sum(cur_vals) / float(len(cur_vals))) / 1000.0, 2)
            max_vals = [int(item.MaxMhz) for item in buf if int(item.MaxMhz) > 0]
            if max_vals:
                return round((sum(max_vals) / float(len(max_vals))) / 1000.0, 2)
        except Exception:
            pass
        return None

    def _read_ram(self) -> tuple[float, float, float]:
        if self._k32 is None:
            return (0.0, 0.0, 0.0)
        try:
            ms = _MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if not self._k32.GlobalMemoryStatusEx(ctypes.byref(ms)) or ms.ullTotalPhys <= 0:
                return (0.0, 0.0, 0.0)
            total_gb = float(ms.ullTotalPhys) / (1024.0 ** 3)
            used_bytes = max(0, int(ms.ullTotalPhys) - int(ms.ullAvailPhys))
            used_gb = float(used_bytes) / (1024.0 ** 3)
            pct = max(0.0, min(100.0, (used_gb / total_gb) * 100.0)) if total_gb > 0.0 else float(ms.dwMemoryLoad)
            return (round(used_gb, 1), round(total_gb, 1), round(pct, 1))
        except Exception:
            return (0.0, 0.0, 0.0)

    def _read_nvml(self) -> tuple[float, int | None, float, float]:
        if not self.nvml_available or self._nvml is None or self._nvml_handle is None:
            return (0.0, None, 0.0, 0.0)
        gpu_util = 0.0
        temp_c: int | None = None
        vram_used_mb = 0.0
        vram_total_mb = 0.0
        try:
            util = _NVML_UTILIZATION()
            if self._nvml.nvmlDeviceGetUtilizationRates(self._nvml_handle, ctypes.byref(util)) == 0:
                gpu_util = max(0.0, min(100.0, float(util.gpu)))
            t_val = ctypes.c_uint(0)
            if (
                self._nvml.nvmlDeviceGetTemperature(
                    self._nvml_handle,
                    self._NVML_TEMPERATURE_GPU,
                    ctypes.byref(t_val),
                )
                == 0
            ):
                temp_c = int(t_val.value)
            mem = _NVML_MEMORY()
            if self._nvml.nvmlDeviceGetMemoryInfo(self._nvml_handle, ctypes.byref(mem)) == 0:
                vram_used_mb = round(float(mem.used) / (1024.0 * 1024.0), 1)
                vram_total_mb = round(float(mem.total) / (1024.0 * 1024.0), 1)
        except Exception:
            pass
        return (gpu_util, temp_c, vram_used_mb, vram_total_mb)

    def sample(self) -> dict[str, object]:
        cur_times = self._read_system_times()
        if cur_times is not None and self._last_sys_times is not None:
            di = cur_times[0] - self._last_sys_times[0]
            dk = cur_times[1] - self._last_sys_times[1]
            du = cur_times[2] - self._last_sys_times[2]
            total = dk + du
            if total > 0:
                busy = max(0, total - di)
                raw_pct = max(0.0, min(100.0, (float(busy) / float(total)) * 100.0))
                if self._smoothed_pc_cpu > 0.0:
                    self._smoothed_pc_cpu = 0.65 * raw_pct + 0.35 * self._smoothed_pc_cpu
                else:
                    self._smoothed_pc_cpu = raw_pct
        if cur_times is not None:
            self._last_sys_times = cur_times

        ram_used_gb, ram_total_gb, ram_pct = self._read_ram()
        cpu_ghz = self._read_cpu_ghz()
        cpu_temp_c = self._read_cpu_temp_c()
        if not self._nvml_inited and not self._nvml_init_failed_permanently and os.name == "nt":
            self._init_nvml(self._nvml_paths)
        gpu_util, gpu_temp_c, vram_used_mb, vram_total_mb = self._read_nvml()
        nvml_ok = bool(self.nvml_available and vram_total_mb > 0.0)
        if nvml_ok:
            gpu_name = self.gpu_name
            gpu_backend = "nvml"
            gpu_is_integrated = False
            gpu_tel_ok = True
            self.gpu_backend = gpu_backend
            self.gpu_is_integrated = False
            self.gpu_telemetry_available = True
        elif self._enable_dxgi_fallback:
            self._ensure_dxgi_fallback()
            if self._dxgi_gpu_reader is not None and self._dxgi_gpu_reader.available:
                dx = self._dxgi_gpu_reader.sample()
                gpu_name = str(dx.get("gpu_name") or "")
                gpu_util = float(dx.get("gpu_util_percent") or 0.0)
                gpu_temp_c = dx.get("gpu_temp_c")
                vram_used_mb = float(dx.get("gpu_vram_used_mb") or 0.0)
                vram_total_mb = float(dx.get("gpu_vram_total_mb") or 0.0)
                gpu_backend = str(dx.get("gpu_backend") or "")
                gpu_is_integrated = bool(dx.get("gpu_is_integrated", False))
                gpu_tel_ok = bool(dx.get("gpu_telemetry_available", False))
                self.gpu_name = gpu_name
                self.gpu_backend = gpu_backend
                self.gpu_is_integrated = gpu_is_integrated
                self.gpu_telemetry_available = gpu_tel_ok
            else:
                gpu_name = self.gpu_name
                gpu_backend = ""
                gpu_is_integrated = False
                gpu_tel_ok = False
        else:
            gpu_name = self.gpu_name
            gpu_backend = ""
            gpu_is_integrated = False
            gpu_tel_ok = False
        return {
            "pc_cpu_name": self.cpu_name,
            "pc_cpu_percent": round(float(self._smoothed_pc_cpu), 1),
            "pc_cpu_ghz": cpu_ghz,
            "pc_cpu_temp_c": cpu_temp_c,
            "pc_ram_used_gb": ram_used_gb,
            "pc_ram_total_gb": ram_total_gb,
            "pc_ram_percent": ram_pct,
            "gpu_name": gpu_name,
            "gpu_util_percent": round(float(gpu_util), 1),
            "gpu_temp_c": gpu_temp_c,
            "gpu_vram_used_mb": vram_used_mb,
            "gpu_vram_total_mb": vram_total_mb,
            "nvml_available": nvml_ok,
            "gpu_telemetry_available": gpu_tel_ok,
            "gpu_backend": gpu_backend,
            "gpu_is_integrated": gpu_is_integrated,
        }

    def shutdown(self) -> None:
        if hasattr(self, "_cpu_temp_reader") and self._cpu_temp_reader is not None:
            self._cpu_temp_reader.shutdown()
        if hasattr(self, "_dxgi_gpu_reader") and self._dxgi_gpu_reader is not None:
            self._dxgi_gpu_reader.shutdown()
        if self._nvml_inited and self._nvml is not None:
            try:
                self._nvml.nvmlShutdown()
            except Exception:
                pass
        self._nvml_inited = False
        self._nvml_handle = None
        self.nvml_available = False
        self.gpu_telemetry_available = False


class _SkynetResourceSampler:
    """Zero-dependency Win32 ctypes sampler for SkynetVS process tree (CPU % + WorkingSet MB)."""

    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    def __init__(self) -> None:
        self._last_wall: float = 0.0
        self._last_cpu_100ns: dict[int, int] = {}
        self._smoothed_cpu: float = 0.0
        self._cpu_count: int = max(1, int(os.cpu_count() or 1))
        self._k32 = None
        self._mem_fn = None
        self._supervisor_pid: int = 0
        if os.name == "nt":
            try:
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
                k32.OpenProcess.restype = wintypes.HANDLE
                k32.CloseHandle.argtypes = (wintypes.HANDLE,)
                k32.CloseHandle.restype = wintypes.BOOL
                k32.GetProcessTimes.argtypes = (
                    wintypes.HANDLE,
                    ctypes.POINTER(_FILETIME),
                    ctypes.POINTER(_FILETIME),
                    ctypes.POINTER(_FILETIME),
                    ctypes.POINTER(_FILETIME),
                )
                k32.GetProcessTimes.restype = wintypes.BOOL
                self._k32 = k32
                mem_fn = getattr(k32, "K32GetProcessMemoryInfo", None)
                if mem_fn is None:
                    psapi = ctypes.WinDLL("psapi", use_last_error=True)
                    mem_fn = getattr(psapi, "GetProcessMemoryInfo", None)
                if mem_fn is not None:
                    mem_fn.argtypes = (
                        wintypes.HANDLE,
                        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
                        wintypes.DWORD,
                    )
                    mem_fn.restype = wintypes.BOOL
                    self._mem_fn = mem_fn
                self._supervisor_pid = self._detect_supervisor_pid()
            except Exception:
                self._k32 = None
                self._mem_fn = None

    def _detect_supervisor_pid(self) -> int:
        if self._k32 is None:
            return 0
        ppid = os.getppid()
        if ppid <= 0 or ppid == os.getpid():
            return 0
        try:
            fn = getattr(self._k32, "QueryFullProcessImageNameW", None)
            if fn is None:
                return 0
            fn.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
            fn.restype = wintypes.BOOL
            h = self._k32.OpenProcess(self._PROCESS_QUERY_LIMITED_INFORMATION, False, int(ppid))
            if not h:
                return 0
            try:
                buf = ctypes.create_unicode_buffer(512)
                sz = wintypes.DWORD(512)
                if fn(h, 0, buf, ctypes.byref(sz)):
                    exe_name = os.path.basename(buf.value).lower()
                    if exe_name == "skynetvs.exe":
                        return int(ppid)
            finally:
                self._k32.CloseHandle(h)
        except Exception:
            pass
        return 0

    def _read_pid_stats(self, pid: int) -> tuple[int, float] | None:
        if self._k32 is None or pid <= 0:
            return None
        h = self._k32.OpenProcess(self._PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return None
        try:
            c_ft, e_ft, k_ft, u_ft = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
            cpu_100ns = 0
            if self._k32.GetProcessTimes(
                h,
                ctypes.byref(c_ft),
                ctypes.byref(e_ft),
                ctypes.byref(k_ft),
                ctypes.byref(u_ft),
            ):
                k_val = (int(k_ft.dwHighDateTime) << 32) | int(k_ft.dwLowDateTime)
                u_val = (int(u_ft.dwHighDateTime) << 32) | int(u_ft.dwLowDateTime)
                cpu_100ns = k_val + u_val
            ram_mb = 0.0
            if self._mem_fn is not None:
                pmc = _PROCESS_MEMORY_COUNTERS()
                pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
                if self._mem_fn(h, ctypes.byref(pmc), pmc.cb):
                    ram_mb = float(pmc.WorkingSetSize) / (1024.0 * 1024.0)
            return (cpu_100ns, ram_mb)
        except Exception:
            return None
        finally:
            self._k32.CloseHandle(h)

    def sample(
        self,
        *,
        stt_pids: list[int] | tuple[int, ...] = (),
        tts_pid: int = 0,
        tts_pids: list[int] | tuple[int, ...] = (),
        llm_pids: list[int] | tuple[int, ...] = (),
    ) -> dict:
        now = time.monotonic()
        core_pids = {os.getpid()}
        if self._supervisor_pid > 0:
            core_pids.add(self._supervisor_pid)
        stt_set = {int(p) for p in stt_pids if isinstance(p, int) and p > 0} - core_pids
        tts_raw = list(tts_pids) if tts_pids else ([int(tts_pid)] if isinstance(tts_pid, int) and tts_pid > 0 else [])
        tts_set = {int(p) for p in tts_raw if isinstance(p, int) and p > 0} - core_pids - stt_set
        llm_set = {int(p) for p in llm_pids if isinstance(p, int) and p > 0} - core_pids - stt_set - tts_set
        all_pids = core_pids | stt_set | tts_set | llm_set

        core_ram = 0.0
        stt_ram = 0.0
        tts_ram = 0.0
        llm_ram = 0.0
        new_cpu: dict[int, int] = {}
        delta_100ns = 0
        for pid in all_pids:
            st = self._read_pid_stats(pid)
            if st is None:
                continue
            cpu_val, ram_val = st
            new_cpu[pid] = cpu_val
            if pid in self._last_cpu_100ns and cpu_val >= self._last_cpu_100ns[pid]:
                delta_100ns += cpu_val - self._last_cpu_100ns[pid]
            if pid in stt_set:
                stt_ram += ram_val
            elif pid in tts_set:
                tts_ram += ram_val
            elif pid in llm_set:
                llm_ram += ram_val
            else:
                core_ram += ram_val

        wall_delta = now - self._last_wall if self._last_wall > 0.0 else 0.0
        if wall_delta >= 0.15 and self._last_cpu_100ns:
            raw_pct = ((delta_100ns * 1e-7) / (wall_delta * self._cpu_count)) * 100.0
            raw_pct = max(0.0, min(100.0, raw_pct))
            self._smoothed_cpu = 0.55 * raw_pct + 0.45 * self._smoothed_cpu
        self._last_wall = now
        self._last_cpu_100ns = new_cpu

        return {
            "cpu_percent": round(float(self._smoothed_cpu), 1),
            "ram_total_mb": round(core_ram + stt_ram + tts_ram + llm_ram, 1),
            "core_ram_mb": round(core_ram, 1),
            "stt_ram_mb": round(stt_ram, 1),
            "tts_ram_mb": round(tts_ram, 1),
            "llm_ram_mb": round(llm_ram, 1),
            "pids": sorted(new_cpu.keys()),
        }


class SkynetToast(QWidget):
    """Non-blocking dark-glass mini-toast (0 keyboard/game focus steal, auto-hides in 4.5 s)."""

    DEFAULT_DURATION_MS = 4500

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SkynetToast")
        self.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet(DESKTOP_QSS)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.frame = QFrame(self)
        self.frame.setObjectName("SkynetToastFrame")
        fl = QVBoxLayout(self.frame)
        fl.setContentsMargins(13, 10, 11, 10)
        fl.setSpacing(4)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.title_label = QLabel("SkynetVS", self.frame)
        self.title_label.setTextFormat(Qt.PlainText)
        self.title_label.setStyleSheet("color:#8ef5e4;font-size:12px;font-weight:700;")
        self.btn_close = QPushButton("", self.frame)
        self.btn_close.setObjectName("IconBtn")
        self.btn_close.setFixedSize(20, 20)
        self.btn_close.setIconSize(QSize(11, 11))
        self.btn_close.setIcon(make_icon("close", 11, "#9eb8b4"))
        self.btn_close.setFocusPolicy(Qt.NoFocus)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.clicked.connect(self.hide)
        head.addWidget(self.title_label, 1)
        head.addWidget(self.btn_close)
        fl.addLayout(head)

        self.body_label = QLabel("", self.frame)
        self.body_label.setTextFormat(Qt.PlainText)
        self.body_label.setWordWrap(True)
        self.body_label.setStyleSheet("color:#eaf4f2;font-size:12px;")
        fl.addWidget(self.body_label)

        outer.addWidget(self.frame)
        self.setFixedWidth(328)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_message(
        self,
        title: str,
        message: str,
        *,
        workarea: QRect | None = None,
        duration_ms: int = DEFAULT_DURATION_MS,
    ) -> None:
        self.title_label.setText(str(title or "SkynetVS").strip() or "SkynetVS")
        self.body_label.setText(str(message or "").strip())
        self.adjustSize()
        wa = workarea
        if wa is None or wa.isNull():
            screen = QApplication.primaryScreen()
            wa = QRect(screen.availableGeometry()) if screen is not None else QRect(0, 0, 1536, 816)
        pad = 14
        x = max(wa.left() + pad, wa.right() - self.width() - pad + 1)
        y = max(wa.top() + pad, wa.bottom() - self.height() - pad + 1)
        self.move(x, y)
        self.show()
        self.raise_()
        self._hide_timer.start(max(500, int(duration_ms)))

    def mousePressEvent(self, event) -> None:
        self._hide_timer.stop()
        self.hide()
        event.accept()


class ProductionDesktopShell(DesktopShellCoordinator):
    """Full Desktop 3.2 shell running on top of a real skynet.desk.Desktop controller."""

    def __init__(
        self,
        desktop,
        *,
        orb_backend: str = "auto",
        animated: bool = True,
        workarea: QRect | None = None,
    ):
        self.desktop = desktop
        self._want_animated = bool(animated)
        self._active = False
        self._shut_down = False
        self._system_start_logged = False
        self._active_turn_perf = None
        self._waiting_turn_perf = None
        self._queue_turn_perf = None
        self._devtunnel_turn_perf = None
        self._update_turn_perf = None
        self._last_gaming_guard_check: float = 0.0
        self._last_gaming_guard_parked: bool = False
        self._last_vad_prewarm_ts: float = -1e9
        self._last_ttfa_observed_val: float | None = None
        self._last_ttfa_observed_at: float = 0.0
        self._classic_tray_menu: QMenu | None = None
        self._modern_tray_menu: QMenu | None = None
        self._tray_actions: dict[str, object] = {}
        self._tray_hooked: bool = False
        self._classic_tray_show_message = None
        self._toast: SkynetToast | None = None
        self._hardware_tier: int = 3
        self._hardware_tier_label: str = "tier3_flagship"
        self._power_status: dict[str, object] = {
            "has_battery": False,
            "on_battery": False,
            "ac_online": True,
            "battery_percent": None,
            "battery_saver": False,
        }
        self._eco_battery_active: bool = False
        self._power_state_initialized: bool = False
        self._last_power_check: float = 0.0
        self._hw_profile_logged: bool = False
        self._live_dictation_stream_ticket: str = ""
        self._live_dictation_stream_ticks: int = 0
        self._last_dictation_command_ts: float = 0.0
        self._dictation_hold_active: bool = False
        self._waiting_source: str = "text"
        self._waiting_command: str = ""
        self._pending_export_dest_name: str = ""
        self._last_action_page: str | None = None
        self._reminders_speak_payload: dict | None = None
        self._scenario_confirm_payload: dict | None = None
        self._voice_update_state: str = ""
        self._voice_update_source: str = "text"
        self._voice_update_version: str = ""
        self._voice_update_run_id: int = 0
        self._voice_update_apply_deadline: float = 0.0
        self._voice_update_apply_timer = QTimer()
        self._voice_update_apply_timer.setInterval(80)
        self._voice_update_apply_timer.timeout.connect(self._try_apply_voice_update)
        self._devtunnel_bridge = _DevTunnelSignalBridge()
        self._devtunnel_bridge.progress.connect(self._on_devtunnel_progress)
        self._devtunnel_bridge.finished.connect(self._on_devtunnel_finished)
        self._devtunnel_active: bool = False
        self._devtunnel_run_id: int = 0
        self._devtunnel_source: str = "text"
        self._devtunnel_cmd: str = ""
        self._devtunnel_action: str = ""
        self._devtunnel_in_queue: bool = False
        self._devtunnel_cancel_event: threading.Event | None = None
        self._devtunnel_thread: threading.Thread | None = None
        self._cognitive_bridge = _CognitiveSignalBridge()
        self._cognitive_bridge.delta.connect(self._on_cognitive_voice_delta)
        self._cognitive_bridge.finished.connect(self._on_cognitive_voice_finished)
        self._cognitive_active: bool = False
        self._cognitive_run_id: int = 0
        self._cognitive_prompt: str = ""
        self._cognitive_source: str = "voice"
        self._cognitive_text_acc: str = ""
        self._cognitive_last_ui_ts: float = 0.0
        self._cognitive_cancel_event: threading.Event | None = None
        self._cognitive_sentence_q = None
        self._cognitive_thread: threading.Thread | None = None
        self._cognitive_voice_history: list[dict[str, str]] = []
        self._last_cognitive_voice_sentences: list[str] = []
        self._cognitive_tts_sink = None
        self._allow_cognitive_in_smoke: bool = False
        self._last_gaming_load_level: str = "none"
        self._last_gpu_vram_used_mb: float = 0.0
        self._last_gpu_vram_total_mb: float = 0.0
        self._last_gpu_util_pct: float | None = None
        self._dialogue_followup_open: bool = False
        self._dialogue_followup_paused: bool = False
        self._dialogue_followup_remaining: float = 0.0
        self._dialogue_followup_last_ts: float = 0.0
        self._dialogue_followup_pending_after_speak: bool = False
        self._dialogue_followup_listening: bool = False
        self._current_turn_from_dialogue_followup: bool = False
        self._cognitive_audio_inflight_run_id: int = 0
        self._cognitive_audio_done_run_id: int = 0
        self._dialogue_followup_clock = time.monotonic
        self._dialogue_followup_timer = QTimer()
        self._dialogue_followup_timer.setInterval(200)
        self._dialogue_followup_timer.timeout.connect(self._tick_dialogue_followup)
        self._recycle_manually_disabled_in_session: bool = False
        self._queue_steps: list[str] = []
        self._queue_raw_steps: list[str] = []
        self._queue_skipped_segments: list[str] = []
        self._queue_total_segments: int = 0
        self._queue_stopped_before_focus: bool = False
        self._queue_index: int = -1
        self._queue_source: str = "text"
        try:
            from skynet.nlu.app_atlas import ensure_background_scan

            ensure_background_scan()
        except Exception:
            pass
        self._queue_state: str = ""
        self._queue_completed: list[str] = []
        self._queue_read_answers: list[str] = []
        self._queue_screen_answers: list[str] = []
        self._queue_last_skill: str = ""
        self._queue_last_message: str = ""
        self._queue_had_audio_skill: bool = False
        self._queue_current_open_app_code: str = ""
        self._queue_current_close_app_code: str = ""
        self._queue_preapproved_close_codes: frozenset[str] = frozenset()
        self._queue_opened_app_code: str = ""
        self._queue_barrier_app_code: str = ""
        self._queue_barrier_deadline: float = 0.0
        self._queue_suppress_tts: bool = False
        self._queue_barrier_timer = QTimer()
        self._queue_barrier_timer.setInterval(60)
        self._queue_barrier_timer.timeout.connect(self._tick_queue_barrier)
        self._queue_step_timer = QTimer()
        self._queue_step_timer.setSingleShot(True)
        self._queue_step_timer.timeout.connect(self._on_queue_step_timer)
        if getattr(desktop, "modern_shell", None) is None:
            desktop.modern_shell = self
        ducker_obj = getattr(desktop, "ducker", None)
        if ducker_obj is not None and hasattr(ducker_obj, "set_hold_predicate"):
            ducker_obj.set_hold_predicate(
                lambda _d=desktop: (
                    not _d.host.closed
                    and bool(_d.host.dictating())
                    and bool(_d.standby)
                    and not bool(_d.exiting)
                    and not bool(_d.stopping())
                    and bool(_d.options.get("audio_ducking", False))
                )
            )
        orig_stop_audio = getattr(desktop, "stop_audio", None)
        if callable(orig_stop_audio) and not getattr(orig_stop_audio, "_sv_stream_rollback_wrapped", False):
            def _stop_audio_with_live_rollback():
                try:
                    self.cancel_cognitive_voice_turn()
                except Exception:
                    pass
                try:
                    if hasattr(desktop.speech, "close_dictation_session"):
                        desktop.speech.close_dictation_session()
                except Exception:
                    pass
                if not desktop.host.closed and desktop.host.dictating():
                    try:
                        if hasattr(desktop.speech, "clear_live_dictation_partial"):
                            desktop.speech.clear_live_dictation_partial()
                        desktop.client.invoke("rollback_stream_field", "")
                    except Exception:
                        pass
                return orig_stop_audio()

            _stop_audio_with_live_rollback._sv_stream_rollback_wrapped = True
            desktop.stop_audio = _stop_audio_with_live_rollback
        orig_has_clar = getattr(desktop, "_has_unconsumed_clarify_direct_listen", None)
        if callable(orig_has_clar) and not getattr(orig_has_clar, "_sv_scenario_wrapped", False):
            def _extended_has_clarify_direct_listen() -> bool:
                if orig_has_clar():
                    return True
                nonce = getattr(desktop, "_direct_clarify_nonce", None)
                if not nonce or desktop.host.closed:
                    return False
                if getattr(desktop.host, "policy", "strict_lab") != "ergonomic":
                    return False
                clar = self.state.pending_clarification
                return bool(
                    clar is not None
                    and clar.nonce == nonce
                    and clar.code == "scenario_close_confirm"
                    and desktop.host.clock() < clar.until
                )

            _extended_has_clarify_direct_listen._sv_scenario_wrapped = True
            desktop._has_unconsumed_clarify_direct_listen = _extended_has_clarify_direct_listen

        # Wrap Desktop.listen / completed / quiet in-shell so frozen src/skynet/desk.py keeps 0 bytes diff
        orig_listen = getattr(desktop, "listen", None)
        if callable(orig_listen) and not getattr(orig_listen, "_sv_df_wrapped", False):
            def _listen_with_dialogue_followup():
                if (
                    not desktop.stopping()
                    and desktop.worker is None
                    and desktop.standby
                    and desktop.modern_active
                    and desktop.speech.name == desktop.options.get("model")
                    and not desktop.host.dictating()
                    and not desktop.host.pending
                    and not desktop._command_window_open
                    and not desktop._command_window_has_blocking_state()
                    and not desktop._has_unconsumed_clarify_direct_listen()
                    and self.is_dialogue_followup_open()
                ):
                    if self._open_dialogue_followup_listen():
                        return
                return orig_listen()

            _listen_with_dialogue_followup._sv_df_wrapped = True
            desktop.listen = _listen_with_dialogue_followup

        orig_completed = getattr(desktop, "completed", None)
        if callable(orig_completed) and not getattr(orig_completed, "_sv_df_wrapped", False):
            def _completed_with_dialogue_followup(kind, ticket, result):
                was_df = bool(kind == "listen" and self._dialogue_followup_listening)
                if kind == "listen":
                    self._dialogue_followup_listening = False
                if kind == "speak":
                    inflight_rid = self._cognitive_audio_inflight_run_id
                    if inflight_rid:
                        self._cognitive_audio_inflight_run_id = 0
                        if result is not None:
                            self._cognitive_audio_done_run_id = inflight_rid
                    if result is not None:
                        self.on_voice_speak_completed(result)
                self._current_turn_from_dialogue_followup = was_df
                try:
                    return orig_completed(kind, ticket, result)
                finally:
                    self._current_turn_from_dialogue_followup = False

            _completed_with_dialogue_followup._sv_df_wrapped = True
            desktop.completed = _completed_with_dialogue_followup

        orig_quiet = getattr(desktop, "quiet", None)
        if callable(orig_quiet) and not getattr(orig_quiet, "_sv_df_wrapped", False):
            def _quiet_with_dialogue_followup():
                self._dialogue_followup_listening = False
                self.close_dialogue_followup_window()
                return orig_quiet()

            _quiet_with_dialogue_followup._sv_df_wrapped = True
            desktop.quiet = _quiet_with_dialogue_followup
        if workarea is None:
            screen = QApplication.primaryScreen()
            workarea = QRect(screen.availableGeometry()) if screen is not None else QRect(0, 0, 1536, 816)

        voice = VoiceSourceAdapter.from_desktop(desktop)
        voice._snapshot_fn = self._read_ui_voice_state
        voice._level_fn = self._read_ui_mic_level
        commands = HostCommandService(desktop.client)
        super().__init__(
            commands,
            voice,
            orb_backend=orb_backend,
            animated=animated,
            workarea=workarea,
            enable_calendar_edits=True,
        )

        # Production metadata (real profile name & version, zero lab simulation markers)
        self.state.is_production = True
        self.state.app_version = APP_VERSION
        self.state.profile_label = desktop.host.profile.path.name
        self.state.spoken_mode = desktop.get_spoken_mode()
        mode_opt = str(desktop.options.get("compact_mode", "B"))
        self.state.behavior = BehaviorMode.AUTO_EXPAND if mode_opt == "A" else BehaviorMode.SILENT
        self.state.global_hotkey = bool(desktop.options.get("global_hotkey", True))
        from skynet.nlu.tts_local_v2 import load_voice_prefs, voice_prefs_path

        prof_path = None if desktop.host.closed else desktop.host.profile.path
        vp = load_voice_prefs(prof_path)
        has_vp_file = bool(prof_path is not None and voice_prefs_path(prof_path).is_file())
        self.state.orb_style = str(vp.get("orb_style") or "salvation_ruby")
        self.state.orb_voice_wave = bool(vp.get("orb_voice_wave", True))
        self.state.stage_neural_bg = bool(vp.get("stage_neural_bg", True))
        if has_vp_file:
            self.state.show_stage_hud = bool(vp.get("show_stage_hud", True))
        else:
            self.state.show_stage_hud = bool(desktop.options.get("show_stage_hud", vp.get("show_stage_hud", True)))
        desktop.options["orb_style"] = self.state.orb_style
        desktop.options["orb_voice_wave"] = self.state.orb_voice_wave
        desktop.options["stage_neural_bg"] = self.state.stage_neural_bg
        desktop.options["show_stage_hud"] = self.state.show_stage_hud
        desktop.options["eco_battery_mode"] = bool(vp.get("eco_battery_mode", True))
        desktop.options["voice_register"] = str(vp.get("voice_register") or "auto")
        desktop.options["llm_mode"] = str(vp.get("llm_mode") or "auto_hybrid")
        desktop.options["llm_ctx_size"] = int(vp.get("llm_ctx_size", 4096) or 4096)
        desktop.options["dialogue_followup_window"] = bool(vp.get("dialogue_followup_window", True))
        self._cw_verified_speaker: tuple[object, float] | None = None
        self._active_voice_speaker_name: str = ""
        self._active_voice_speaker_role: str = "owner"
        self._voice_register_local_dt_override = None
        from skynet.nlu.cognitive_core_v2 import (
            CognitiveCoreClientV2,
            load_cognitive_voice_history_v2,
            voice_history_message_limit_v2,
        )

        self.cognitive_core = CognitiveCoreClientV2(
            mode=desktop.options["llm_mode"],
            assets_root=getattr(desktop.port.assets, "root", None),
            profile_path=prof_path,
            idle_exit_sec=float(vp.get("gpu_idle_park_sec", 1200) or 1200),
            n_ctx=int(desktop.options["llm_ctx_size"]),
            before_gpu_wake_cb=self._evict_peers_before_llm_wake,
        )
        desktop.cognitive_core = self.cognitive_core
        if prof_path is not None:
            self._cognitive_voice_history = load_cognitive_voice_history_v2(
                prof_path,
                max_messages=voice_history_message_limit_v2(int(desktop.options["llm_ctx_size"])),
            )
        self.orb.set_style(self.state.orb_style)
        self.orb.set_voice_wave(self.state.orb_voice_wave)
        self.expanded.apply_state(self.state)
        self._resource_sampler = _SkynetResourceSampler()
        self._pc_hw_sampler = _PcHardwareSampler()
        self._pc_cpu_fast_sample_pending: bool = False
        self._stage_telemetry_timer = QTimer()
        self._stage_telemetry_timer.setInterval(1000)
        self._stage_telemetry_timer.timeout.connect(self._sample_stage_telemetry)
        saved_pos = desktop.options.get("compact_pos")
        if (
            isinstance(saved_pos, (list, tuple))
            and len(saved_pos) == 2
            and type(saved_pos[0]) is int
            and type(saved_pos[1]) is int
        ):
            cx = max(
                self._workarea.left() + EDGE_PAD,
                min(saved_pos[0], self._workarea.right() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1),
            )
            cy = max(
                self._workarea.top() + EDGE_PAD,
                min(saved_pos[1], self._workarea.bottom() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1),
            )
            self.state.compact_pos = (cx, cy)
        self.hotkey_manager = GlobalHotkeyManager(self._on_global_hotkey)

        # Build and install all 7 real Desktop 3.2 pages
        self.reminders_page = RemindersPage(desktop, self.expanded)
        self.chat_page = CoreChatPage(desktop, self.expanded)
        self.learning_page = LearningPage(desktop, self.expanded)
        self.windows_page = WindowsRecordingPage(desktop, self.expanded)
        self.tunnels_page = TunnelsPage(desktop, self.expanded)
        self.settings_page = SettingsPage(desktop, self.expanded)
        self.diagnostics_page = DiagnosticsPage(desktop, self._orb_backend_label, self.expanded)

        self.expanded.install_production_pages(
            {
                "reminders": self.reminders_page,
                "chat": self.chat_page,
                "learning": self.learning_page,
                "capture": self.windows_page,
                "tunnels": self.tunnels_page,
                "settings": self.settings_page,
                "diagnostics": self.diagnostics_page,
            },
            app_version=APP_VERSION,
            profile_label=self.state.profile_label,
        )
        from skynet.nlu.reply_variants_v2 import ReplyVariantsV2

        self._reply_variants = ReplyVariantsV2()
        app_icon = load_app_icon()
        if not app_icon.isNull():
            self.expanded.setWindowIcon(app_icon)
            self.compact.setWindowIcon(app_icon)
            desktop.setWindowIcon(app_icon)
            if not desktop.smoke and getattr(desktop, "tray", None) is not None:
                try:
                    desktop.tray.setIcon(app_icon)
                except Exception:
                    pass
        else:
            self.expanded.setWindowIcon(desktop.windowIcon())
            self.compact.setWindowIcon(desktop.windowIcon())
        self.expanded._close_handler = self._on_expanded_close
        self.expanded._smoke_mode = bool(getattr(desktop, "smoke", False))

        # Wire real page signals
        self.expanded.switch_to_classic_requested.connect(desktop.open_classic_ui)
        self.expanded.page_selected.connect(self._on_page_selected)
        self.reminders_page.command_requested.connect(
            lambda txt: self._run_page_command(txt, stay_on_page=True, source_page="reminders")
        )
        self.reminders_page.decision_proposed.connect(self._present_external_proposal)
        self.reminders_page.state_refreshed.connect(self._after_page_mutation)
        self.learning_page.decision_proposed.connect(self._present_external_proposal)
        self.learning_page.state_refreshed.connect(self._after_page_mutation)
        sc_run_sig = getattr(self.learning_page, "scenario_run_requested", None)
        if sc_run_sig is not None:
            sc_run_sig.connect(self._run_personal_scenario)
        seed_chat_sig = getattr(self.learning_page, "open_seed_in_chat_requested", None)
        if seed_chat_sig is not None:
            seed_chat_sig.connect(self._open_seed_in_chat)
        self.windows_page.command_requested.connect(
            lambda txt: self._run_page_command(txt, stay_on_page=True, source_page="capture")
        )
        rec_direct_sig = getattr(self.windows_page, "start_recording_direct_requested", None)
        if rec_direct_sig is not None:
            rec_direct_sig.connect(self.start_recording_direct)
        export_sig = getattr(self.windows_page, "export_requested", None)
        if export_sig is not None:
            export_sig.connect(self.export_recording_inline)
        cancel_bg_sig = getattr(self.windows_page, "cancel_background_requested", None)
        if cancel_bg_sig is not None:
            cancel_bg_sig.connect(self.cancel_background)
        self.settings_page.switch_to_classic_requested.connect(desktop.open_classic_ui)
        self.settings_page.compact_mode_changed.connect(self._on_compact_mode_saved)
        self.settings_page.open_updates_requested.connect(lambda: self.open_expanded("diagnostics"))
        hotkey_sig = getattr(self.settings_page, "global_hotkey_changed", None)
        if hotkey_sig is not None:
            hotkey_sig.connect(self._on_settings_global_hotkey_changed)
        diag_classic_sig = getattr(self.diagnostics_page, "switch_to_classic_requested", None)
        if diag_classic_sig is not None:
            diag_classic_sig.connect(desktop.open_classic_ui)
        diag_import_sig = getattr(self.diagnostics_page, "open_import_wizard_requested", None)
        if diag_import_sig is not None:
            diag_import_sig.connect(self._open_import_wizard_from_diagnostics)
        up = getattr(self.diagnostics_page, "update_panel", None)
        if up is not None:
            up.check_finished.connect(self._on_voice_update_check_finished)
            up.download_progress.connect(self._on_voice_update_download_progress)
            up.download_finished.connect(self._on_voice_update_download_finished)
            if hasattr(up, "supervisor_refused"):
                up.supervisor_refused.connect(self._on_voice_update_supervisor_refused)
        self._voice_update_was_standby: bool = False

        # In production, Stop Recording pill routes through Modern UI without classic send()/quiet().
        for view in (self.compact, self.expanded):
            try:
                view.stop_recording_requested.disconnect(self.stop_recording)
            except (TypeError, RuntimeError):
                pass
            view.stop_recording_requested.connect(self.stop_recording_modern)

        self.expanded.select_page("commands")
        self.expanded.page_selected.connect(self._on_expanded_page_selected)

    def _on_expanded_page_selected(self, _page: str) -> None:
        self._sync_stage_telemetry_timer(sample_now=True)

    def _should_poll_stage_telemetry(self) -> bool:
        if self._shut_down or not self._active:
            return False
        if not bool(getattr(self.state, "show_stage_hud", True)):
            return False
        return bool(
            self.expanded.isVisible()
            and not self.expanded.isMinimized()
            and self.expanded.current_page == "commands"
        )

    def _on_fast_pc_cpu_sample(self) -> None:
        self._pc_cpu_fast_sample_pending = False
        if self._shut_down or not self._should_poll_stage_telemetry():
            return
        self._sample_stage_telemetry()

    def _sync_stage_telemetry_timer(self, *, sample_now: bool = False) -> None:
        if not hasattr(self, "_stage_telemetry_timer"):
            return
        if self._should_poll_stage_telemetry():
            if not self._stage_telemetry_timer.isActive():
                self._stage_telemetry_timer.start()
            if sample_now:
                self._sample_stage_telemetry()
            pc_sampler = getattr(self, "_pc_hw_sampler", None)
            if (
                pc_sampler is not None
                and float(getattr(pc_sampler, "_smoothed_pc_cpu", 0.0) or 0.0) <= 0.0
                and not getattr(self, "_pc_cpu_fast_sample_pending", False)
            ):
                self._pc_cpu_fast_sample_pending = True
                QTimer.singleShot(180, self._on_fast_pc_cpu_sample)
        else:
            if self._stage_telemetry_timer.isActive():
                self._stage_telemetry_timer.stop()
            if hasattr(self.expanded, "apply_stage_telemetry"):
                self.expanded.apply_stage_telemetry(self.state)

    @property
    def _hw_tier(self) -> int:
        return int(getattr(self, "_hardware_tier", 0))

    @_hw_tier.setter
    def _hw_tier(self, value: int) -> None:
        self._hardware_tier = int(value)

    @property
    def _on_battery(self) -> bool:
        pwr = getattr(self, "_power_status", None)
        return bool(pwr.get("on_battery", False)) if isinstance(pwr, dict) else False

    @_on_battery.setter
    def _on_battery(self, value: bool) -> None:
        pwr = getattr(self, "_power_status", None)
        if not isinstance(pwr, dict):
            self._power_status = {"on_battery": bool(value)}
        else:
            pwr["on_battery"] = bool(value)

    def _detect_hardware_tier(self, pc: dict[str, object] | None = None) -> tuple[int, str]:
        from skynet.nlu.vram_governor_v2 import classify_hardware_tier_v2

        sample = pc
        if sample is None:
            pc_sampler = getattr(self, "_pc_hw_sampler", None)
            sample = pc_sampler.sample() if pc_sampler is not None else {}
        gpu_ok = bool(sample.get("nvml_available") or sample.get("gpu_telemetry_available"))
        vram_mb = float(sample.get("gpu_vram_total_mb") or 0.0)
        ram_gb = float(sample.get("pc_ram_total_gb") or 0.0)
        has_discrete = bool(gpu_ok and not bool(sample.get("gpu_is_integrated", False)) and vram_mb >= 1024.0)
        tier, label = classify_hardware_tier_v2(
            dedicated_vram_mb=vram_mb,
            ram_total_gb=ram_gb,
            has_discrete_gpu=has_discrete,
        )
        self._hardware_tier = int(tier)
        self._hardware_tier_label = str(label)
        speech = getattr(self.desktop, "speech", None)
        if speech is not None and hasattr(speech, "set_hardware_vram_profile"):
            speech.set_hardware_vram_profile(tier, vram_mb if has_discrete else 0.0)
        cog = getattr(self, "cognitive_core", None)
        if cog is not None and hasattr(cog, "set_hardware_profile"):
            cog.set_hardware_profile(tier, vram_mb if has_discrete else 0.0)
        return (tier, label)

    def _sync_power_profile(
        self,
        *,
        force: bool = False,
        power_status: dict[str, object] | None = None,
    ) -> bool:
        from skynet.nlu.vram_governor_v2 import VramGovernorV2, read_system_power_status_v2

        status = dict(power_status) if power_status is not None else read_system_power_status_v2()
        on_battery = bool(status.get("on_battery", False))
        battery_pct = status.get("battery_percent")
        eco_pref = bool(self.desktop.options.get("eco_battery_mode", True))
        eco_active = bool(eco_pref and on_battery)

        prev_init = bool(self._power_state_initialized)
        prev_on_bat = bool(self._power_status.get("on_battery", False))
        prev_eco = bool(self._eco_battery_active)
        self._power_status = status
        self._eco_battery_active = eco_active
        self._power_state_initialized = True

        if force or not prev_init or eco_active != prev_eco or on_battery != prev_on_bat:
            if hasattr(self, "orb") and hasattr(self.orb, "set_eco_fps"):
                self.orb.set_eco_fps(eco_active)
            compact_orb = getattr(getattr(self, "compact", None), "orb", None)
            if compact_orb is not None and compact_orb is not getattr(self, "orb", None) and hasattr(compact_orb, "set_eco_fps"):
                compact_orb.set_eco_fps(eco_active)
            if hasattr(self, "_stage_telemetry_timer"):
                self._stage_telemetry_timer.setInterval(2500 if eco_active else 1000)
            user_saved_idle = self.desktop.options.get("gpu_idle_park_sec", 1200)
            user_idle_int = user_saved_idle if type(user_saved_idle) is int else 1200
            eff_idle = VramGovernorV2.effective_idle_park_sec(
                user_idle_int,
                on_battery=on_battery,
                eco_battery_mode=eco_pref,
            )
            speech = getattr(self.desktop, "speech", None)
            if speech is not None and hasattr(speech, "set_gpu_idle_park_sec"):
                speech.set_gpu_idle_park_sec(eff_idle, async_rpc=True)
            cog = getattr(self, "cognitive_core", None)
            if cog is not None and hasattr(cog, "set_idle_park_sec"):
                cog.set_idle_park_sec(eff_idle)
            if prev_init and on_battery != prev_on_bat:
                try:
                    from skynet import voice as skynet_voice

                    pct_txt = f" ({int(battery_pct)}%)" if isinstance(battery_pct, int) else ""
                    if on_battery:
                        eco_txt = " · Эко-режим активен (30 FPS / выгрузка ИИ 15 с)" if eco_active else ""
                        skynet_voice.trace_log("[СИСТЕМА]", f"питание: Сеть AC -> Батарея{pct_txt}{eco_txt}")
                    else:
                        skynet_voice.trace_log("[СИСТЕМА]", f"питание: Батарея -> Сеть AC{pct_txt}")
                except Exception:
                    pass
        return eco_active

    def _poll_power_status(self, *, now: float | None = None, force: bool = False) -> bool:
        if not hasattr(self, "_stage_telemetry_timer"):
            return False
        now_m = time.monotonic() if now is None else float(now)
        if not force and self._power_state_initialized and (now_m - self._last_power_check) < 3.0:
            return bool(self._eco_battery_active)
        self._last_power_check = now_m
        return self._sync_power_profile(force=force)

    def _sample_stage_telemetry(self) -> StageTelemetrySnapshot:
        from skynet.nlu.cognitive_core_v2 import get_active_cognitive_telemetry_v2
        from skynet.nlu.stt_local_v2 import get_active_stt_telemetry_v2
        from skynet.nlu.tts_local_v2 import get_active_tts_telemetry_v2
        from skynet.voice import get_last_turn_ttfa_ms

        poll_pwr = getattr(self, "_poll_power_status", None)
        if callable(poll_pwr):
            poll_pwr()
        stt_tel = get_active_stt_telemetry_v2()
        tts_tel = get_active_tts_telemetry_v2()
        llm_tel = get_active_cognitive_telemetry_v2()
        res = self._resource_sampler.sample(
            stt_pids=stt_tel.get("pids") or (),
            tts_pid=int(tts_tel.get("pid") or 0),
            tts_pids=tts_tel.get("pids") or (),
            llm_pids=llm_tel.get("pids") or (),
        )
        pc_sampler = getattr(self, "_pc_hw_sampler", None)
        pc = pc_sampler.sample() if pc_sampler is not None else {}
        stt_vram = float(stt_tel.get("vram_mib") or 0.0)
        tts_vram = float(tts_tel.get("vram_mib") or 0.0)
        llm_vram = float(llm_tel.get("vram_mib") or 0.0)
        gpu_vram_used_mb = float(pc.get("gpu_vram_used_mb") or 0.0)
        gpu_vram_total_mb = float(pc.get("gpu_vram_total_mb") or 0.0)
        gpu_util_pct_val = (
            float(pc.get("gpu_util_percent") or 0.0)
            if bool(pc.get("gpu_telemetry_available", False))
            else None
        )
        self._last_gpu_vram_used_mb = gpu_vram_used_mb
        self._last_gpu_vram_total_mb = gpu_vram_total_mb
        self._last_gpu_util_pct = gpu_util_pct_val
        vram_total_raw = round(stt_vram + tts_vram + llm_vram, 1)
        vram_total = (
            round(min(vram_total_raw, gpu_vram_used_mb), 1)
            if gpu_vram_used_mb > 0.0
            else vram_total_raw
        )
        cog = getattr(self, "cognitive_core", None)
        if cog is not None and hasattr(cog, "set_gpu_vram_snapshot") and gpu_vram_total_mb > 0.0:
            cog.set_gpu_vram_snapshot(gpu_vram_used_mb, gpu_vram_total_mb, gpu_util_pct=gpu_util_pct_val)
        stt_mode = str(stt_tel.get("mode") or "auto_hybrid")
        gaming_parked = bool(getattr(self, "_last_gaming_guard_parked", False))
        if stt_mode == "parakeet_cpu" and tts_tel.get("state") != "warm" and llm_vram <= 0.0:
            gpu_mode = "cpu_only"
        elif stt_mode == "vosk_only" and tts_tel.get("state") != "warm" and llm_vram <= 0.0:
            gpu_mode = "cpu_only"
        elif vram_total > 0.0 or stt_tel.get("state") == "warm" or tts_tel.get("state") == "warm" or llm_tel.get("state") == "warm":
            gpu_mode = "warm_gpu"
        elif gaming_parked:
            gpu_mode = "gaming_parked"
        else:
            gpu_mode = "parked"

        stack_label = {
            "whisper_gpu": "Whisper GPU · FP16",
            "parakeet_cpu": "Parakeet CPU · INT8",
            "vosk_only": "Vosk · Лёгкий",
        }.get(stt_mode, "Zero-Vosk · FP16")

        tunnel_lbl = ""
        if self._devtunnel_active:
            tunnel_lbl = "Туннель · выполняется…"
        elif hasattr(self, "tunnels_page"):
            rows = getattr(self.tunnels_page, "_cached_rows", None)
            if isinstance(rows, list):
                active_cnt = sum(1 for r in rows if isinstance(r, dict) and r.get("running"))
                if active_cnt > 0:
                    tunnel_lbl = f"Туннель · активно ({active_cnt})"

        cpu_brand = str(pc.get("pc_cpu_name") or "")
        raw_pwr = getattr(self, "_power_status", None)
        pwr = raw_pwr if isinstance(raw_pwr, dict) else {}
        bat_pct = pwr.get("battery_percent")
        cur_ttfa = get_last_turn_ttfa_ms()
        now_m = time.monotonic()
        if cur_ttfa is None:
            self._last_ttfa_observed_val = None
            self._last_ttfa_observed_at = 0.0
            ttfa_age_s = None
        else:
            if self._last_ttfa_observed_val != cur_ttfa or self._last_ttfa_observed_at <= 0.0:
                self._last_ttfa_observed_val = cur_ttfa
                self._last_ttfa_observed_at = now_m
            ttfa_age_s = max(0.0, now_m - self._last_ttfa_observed_at)
        snap = StageTelemetrySnapshot(
            cpu_percent=float(res["cpu_percent"]),
            ram_total_mb=float(res["ram_total_mb"]),
            core_ram_mb=float(res["core_ram_mb"]),
            stt_ram_mb=float(res["stt_ram_mb"]),
            tts_ram_mb=float(res["tts_ram_mb"]),
            llm_ram_mb=float(res.get("llm_ram_mb", 0.0)),
            vram_total_mb=vram_total,
            stt_vram_mb=round(stt_vram, 1),
            tts_vram_mb=round(tts_vram, 1),
            llm_vram_mb=round(llm_vram, 1),
            gpu_mode=gpu_mode,
            stack_label=stack_label,
            last_turn_ttfa_ms=cur_ttfa,
            last_turn_ttfa_age_s=ttfa_age_s,
            tunnel_label=tunnel_lbl,
            pc_cpu_name=cpu_brand,
            pc_cpu_percent=float(pc.get("pc_cpu_percent") or 0.0),
            pc_cpu_ghz=pc.get("pc_cpu_ghz"),
            pc_cpu_temp_c=pc.get("pc_cpu_temp_c"),
            pc_ram_used_gb=float(pc.get("pc_ram_used_gb") or 0.0),
            pc_ram_total_gb=float(pc.get("pc_ram_total_gb") or 0.0),
            pc_ram_percent=float(pc.get("pc_ram_percent") or 0.0),
            gpu_name=str(pc.get("gpu_name") or ""),
            gpu_util_percent=float(pc.get("gpu_util_percent") or 0.0),
            gpu_temp_c=pc.get("gpu_temp_c"),
            gpu_vram_used_mb=gpu_vram_used_mb,
            gpu_vram_total_mb=gpu_vram_total_mb,
            nvml_available=bool(pc.get("nvml_available", False)),
            gpu_telemetry_available=bool(pc.get("gpu_telemetry_available", False)),
            gpu_backend=str(pc.get("gpu_backend") or ""),
            gpu_is_integrated=bool(pc.get("gpu_is_integrated", False)),
            hardware_tier=int(getattr(self, "_hardware_tier", 3)),
            on_battery=bool(pwr.get("on_battery", False)),
            battery_percent=int(bat_pct) if isinstance(bat_pct, int) else None,
            eco_battery_active=bool(getattr(self, "_eco_battery_active", False)),
        )
        self.state.pc_cpu_name = cpu_brand
        self.state.telemetry = snap
        if hasattr(self.expanded, "apply_stage_telemetry"):
            self.expanded.apply_stage_telemetry(self.state)
        return snap

    def _orb_backend_label(self) -> str:
        if getattr(self.orb.volume, "software", True):
            return "CPU резерв (llvmpipe)" if self.orb.fallback else "CPU резерв"
        return "GPU OpenGL"

    def _sync_settings_control(self, key: str, value) -> None:
        sp = getattr(self, "settings_page", None)
        if sp is None or not hasattr(sp, "_controls"):
            return
        prev_sync = getattr(sp, "_syncing", False)
        sp._syncing = True
        try:
            w = sp._controls.get(key)
            if w is not None:
                if hasattr(w, "findData") and hasattr(w, "setCurrentIndex"):
                    idx = w.findData(value)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                elif hasattr(w, "setChecked"):
                    w.setChecked(bool(value))
            if key == "spoken_mode":
                chk = sp._controls.get("spoken")
                if chk is not None and hasattr(chk, "setChecked"):
                    chk.setChecked(value != "off")
        finally:
            sp._syncing = prev_sync

    def _sync_windows_waiting(self) -> None:
        wp = getattr(self, "windows_page", None)
        if wp is not None and hasattr(wp, "set_export_waiting"):
            wp.set_export_waiting(self.state.waiting_label, self.state.waiting_cancellable)

    def _on_compact_pos_committed(self, x: int, y: int) -> None:
        super()._on_compact_pos_committed(x, y)
        save_pos = getattr(self.desktop, "save_compact_pos", None)
        if callable(save_pos):
            save_pos(int(x), int(y))

    def _run_page_command(
        self,
        text: str,
        *,
        stay_on_page: bool = False,
        source_page: str = "",
    ) -> None:
        clean = str(text or "").strip()
        if not clean:
            return
        if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic" and stay_on_page:
            self._last_action_page = source_page or None
            if self._expire_stale_pending():
                self._apply_all()
            if self.state.has_active_decision():
                self.state.blocked_second_request = clean
                note = "Сначала примите или отмените текущее решение."
                if source_page == "reminders" and hasattr(self, "reminders_page"):
                    self.reminders_page.note_label.setText(note)
                elif source_page == "capture" and hasattr(self, "windows_page"):
                    self.windows_page.recording_feedback.setText(note)
                self._apply_all()
                return
            self.state.last_user_text = clean
            self.state.blocked_second_request = None
            self.state.teachable_phrase = None
            self.state.voice_suggestion = None
            outcome = self.commands.submit_text(clean)
            if outcome.kind == "clarify_draft":
                self.state.last_result_text = outcome.message
                self.state.add_journal(clean, "Уточните запрос", "warn", outcome.message, source="text")
                if source_page == "reminders" and hasattr(self, "reminders_page"):
                    cb = getattr(self.reminders_page, "on_command_outcome", None)
                    if callable(cb):
                        cb(clean, outcome)
                    else:
                        self.reminders_page.note_label.setText(outcome.message)
                elif source_page == "capture" and hasattr(self, "windows_page"):
                    cb = getattr(self.windows_page, "on_command_outcome", None)
                    if callable(cb):
                        cb(clean, outcome)
                    else:
                        self.windows_page.recording_feedback.setText(outcome.message)
                self._apply_all()
                return
            handled_locally = (
                source_page == "reminders"
                and outcome.kind == "decision"
                and outcome.decision is not None
                and outcome.decision.code == "replace"
                and hasattr(self, "reminders_page")
                and callable(getattr(self.reminders_page, "on_command_outcome", None))
            )
            self._consume_outcome(clean, outcome, independent=True, source="text")
            if source_page == "reminders" and hasattr(self, "reminders_page"):
                cb = getattr(self.reminders_page, "on_command_outcome", None)
                if callable(cb):
                    cb(clean, outcome)
                else:
                    self.reminders_page.note_label.setText(outcome.message)
            elif source_page == "capture" and hasattr(self, "windows_page"):
                cb = getattr(self.windows_page, "on_command_outcome", None)
                if callable(cb):
                    cb(clean, outcome)
                else:
                    self.windows_page.recording_feedback.setText(outcome.message)
            if outcome.kind in ("decision", "clarification") and not handled_locally:
                self.open_expanded("commands")
            return
        self._last_action_page = "commands"
        self.open_expanded("commands")
        self.submit_command(clean, self.state.card_id())

    def export_recording_inline(self, item: str, dest, folder) -> None:
        """Modalless inline recording copy flow staying on WindowsRecordingPage."""
        wp = getattr(self, "windows_page", None)
        if self.desktop.port.background:
            msg = "Дождитесь завершения текущей операции."
            if wp is not None:
                wp.recording_feedback.setText(msg)
            return
        if self.state.has_active_decision():
            msg = "Сначала примите или отмените текущее решение."
            if wp is not None:
                wp.recording_feedback.setText(msg)
            return
        port = self.desktop.port
        dest_name = Path(dest).name if dest is not None else str(item or "")
        self._pending_export_dest_name = dest_name
        port.export_item, port.export_destination, port.export_folder = item, dest, folder
        res: dict = {}
        keep_selection = False
        try:
            res = self.desktop.client.invoke("text", "сохрани копию записи")
            if (
                getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
                and res.get("status") == "ASK"
                and (res.get("preview") or {}).get("skill") == "EXPORT_RECORDING"
            ):
                res = self.desktop.client.invoke("approve", res["nonce"])
            elif res.get("status") == "ASK":
                keep_selection = True
        finally:
            if not keep_selection:
                port.export_item = port.export_destination = port.export_folder = None
        outcome = self.commands.interpret_raw(res, fallback_command="Сохранить копию записи")
        self._last_action_page = "capture"
        self.state.last_user_text = "Сохранить копию записи"
        self._consume_outcome("Сохранить копию записи", outcome, independent=False, source="text")
        if outcome.kind == "completed":
            from skynet import voice as skynet_voice

            skynet_voice.trace_log("[ЗАПИСЬ]", f"экспорт записи завершён · файл={dest_name}")
            self._pending_export_dest_name = ""
        elif outcome.kind not in ("waiting", "decision"):
            self._pending_export_dest_name = ""
        self._sync_windows_waiting()
        if wp is not None:
            cb = getattr(wp, "on_command_outcome", None)
            if callable(cb):
                cb("Сохранить копию записи", outcome)
            else:
                wp.recording_feedback.setText(outcome.message)
            if outcome.kind == "completed":
                ref = getattr(wp, "refresh_recordings", None)
                if callable(ref):
                    ref()

    def _present_external_proposal(self, label: str, raw: dict) -> None:
        """Display a Host ASK proposal prepared by Reminders/Learning on the real Commands card."""
        outcome = self.commands.interpret_raw(raw, fallback_command=label)
        self.state.last_user_text = label
        self.open_expanded("commands")
        self._consume_outcome(label, outcome)

    def sync_spoken_mode_from_desktop(self) -> None:
        mode = self.desktop.get_spoken_mode()
        if self.state.spoken_mode != mode:
            self.state.spoken_mode = mode
            self._apply_all()
        self._sync_settings_control("spoken_mode", self.state.spoken_mode)

    def set_spoken_mode(self, mode: str) -> None:
        self.desktop.set_spoken_mode(mode)
        self.sync_spoken_mode_from_desktop()

    def cycle_spoken_mode(self) -> None:
        self.desktop.cycle_spoken_mode()

    def set_behavior_code(self, code: str) -> None:
        norm = "A" if code == "A" else "B"
        self.set_behavior(BehaviorMode.AUTO_EXPAND if norm == "A" else BehaviorMode.SILENT)
        setter = getattr(self.desktop, "set_compact_mode", None)
        if callable(setter):
            setter(norm)
        else:
            self.desktop.options["compact_mode"] = norm
        self._sync_settings_control("compact_mode", norm)

    def toggle_behavior(self) -> None:
        nxt = "A" if self.state.behavior == BehaviorMode.SILENT else "B"
        self.set_behavior_code(nxt)

    def hide_to_tray(self) -> None:
        if getattr(self.desktop, "tray", None) is not None and self.desktop.tray.isVisible():
            if self.desktop.client.voice.sample:
                self.desktop.stop_audio()
            self.hide_surfaces()
        else:
            self.return_to_compact(collapse_to_orb=True)

    def request_exit(self) -> None:
        self.desktop.exit()

    def set_global_hotkey_enabled(self, enabled: bool) -> bool:
        want = bool(enabled)
        self.state.global_hotkey = want
        if want:
            ok = self.hotkey_manager.register(QApplication.instance())
            if not ok and self.hotkey_manager.last_error:
                self.state.last_result_text = self.hotkey_manager.last_error
            return ok
        self.hotkey_manager.unregister(QApplication.instance())
        return True

    def _on_settings_global_hotkey_changed(self, enabled: bool) -> None:
        want = bool(enabled)
        if self.desktop.smoke and want == self.state.global_hotkey and not self.hotkey_manager.is_registered:
            return
        self.set_global_hotkey_enabled(want)

    def _on_global_hotkey(self) -> None:
        if not self._active or self.desktop.exiting:
            return
        if not self.expanded.isVisible() and not self.compact.isVisible():
            self.orb.set_animated(self._want_animated)
            self.start_polling()
            self.return_to_compact(collapse_to_orb=False)
            if not self.compact.isVisible():
                self.compact.show()
        self.trigger_push_to_talk()

    def _trace_recording_started(self, skill: str) -> None:
        from skynet import native as skynet_native
        from skynet import voice as skynet_voice

        prof_path = None if self.desktop.host.closed else self.desktop.host.profile.path
        prefs = skynet_native.effective_recording_prefs(
            prof_path,
            self.desktop.options,
            smoke=bool(getattr(self.desktop, "smoke", False)),
        )
        audio_kbps = int(prefs.get("audio_bitrate") or 128000) // 1000
        if skill == "START_SCREEN_RECORDING":
            mon_id = str(prefs.get("monitor_id") or "primary")
            preset = str(prefs.get("video_preset") or "720p_15")
            preset_spec = skynet_native.RECORDING_VIDEO_PRESET_MAP.get(preset)
            if preset_spec is not None:
                _, max_h, fps = preset_spec
            else:
                max_h, fps = 720, 15
            mon = skynet_native.resolve_display_monitor(mon_id)
            out_w, out_h = skynet_native.compute_recorder_v2_dimensions(mon.w, mon.h, max_h)
            skynet_voice.trace_log(
                "[ЗАПИСЬ]",
                f"старт записи экрана · экран={mon.id} ({mon.w}×{mon.h} -> {out_w}×{out_h} @ {fps} FPS)"
                f" · пресет={preset} · аудио={audio_kbps} kbps",
            )
        elif skill == "START_AUDIO_RECORDING":
            skynet_voice.trace_log(
                "[ЗАПИСЬ]",
                f"старт записи звука · аудио={audio_kbps} kbps",
            )

    def start_recording_direct(self, skill: str) -> None:
        if skill not in ("START_SCREEN_RECORDING", "START_AUDIO_RECORDING"):
            return
        label = "Запись экрана" if skill == "START_SCREEN_RECORDING" else "Запись звука"
        outcome = self.commands.start_recording_direct(skill)
        self._last_action_page = "capture"
        self.state.last_user_text = label
        self._consume_outcome(label, outcome, independent=True, source="text")
        if outcome.kind == "completed":
            self._trace_recording_started(skill)
        if hasattr(self, "windows_page"):
            self.windows_page.recording_feedback.setText(outcome.message)

    def _enter_waiting(self, raw: dict, *, command: str, source: str) -> None:
        code = str(raw.get("code") or "")
        skill = str(raw.get("skill") or raw.get("action") or "")
        self._waiting_source = source or "text"
        self._waiting_command = command
        if code == "recording_busy":
            self.desktop.capture_state()
        else:
            self.desktop.background_epoch = self.desktop.host.epoch
            if code == "capture_start":
                self.desktop.capture_state()
        self.desktop.warm_edge_socket_if_ready()
        if self.desktop.is_command_window_open():
            self.desktop.pause_command_window()
        fast_bg = skill == "WEATHER" or code in (
            "network_busy",
            "network",
            "launch_lookup",
            "media_lookup",
            "window_lookup",
        )
        spoken_mode = self.desktop.get_spoken_mode()
        will_speak = spoken_mode == "always" or (
            spoken_mode == "voice_only" and self._waiting_source == "voice"
        )
        if (
            fast_bg
            and will_speak
            and self.desktop.worker is not None
            and self.desktop.stop_event is not None
            and self.desktop.stop_event.kind == "address"
        ):
            self.desktop.ticket = None
            self.desktop.client.voice.listener = None
            self.desktop.stop_event.set()
            self.desktop.refresh_audio()
        self.state.waiting_label = _WAITING_LABELS.get(code, "Ожидаю ответ службы…")
        self.state.waiting_cancellable = code not in ("recording_busy", "audio_busy")
        self._sync_windows_waiting()

    def update_background_progress(self, job) -> None:
        if job is None:
            return
        if self._queue_state == "waiting_bg":
            return
        label = self.state.waiting_label
        cancellable = self.state.waiting_cancellable
        if self.desktop.starting_capture():
            stopping = job.cancelled.is_set()
            label = "Отменяю запуск записи…" if stopping else "Подготавливаю запись…"
            cancellable = not stopping
        elif getattr(job, "audio", None):
            label = "Проверяю остановку звука…"
            cancellable = False
        elif getattr(job, "guarded", False):
            if job.cancelled.is_set() or getattr(job, "claimed", False):
                cancellable = False
                if job.cancelled.is_set():
                    label = "Отменяю операцию…"
                elif getattr(job, "window", False):
                    label = "Проверяю окно…"
                elif getattr(getattr(job, "media", None), "launch_mode", False):
                    label = "Запускаю Яндекс Музыку…"
                else:
                    label = "Проверяю плеер…"
        elif getattr(job, "transfer", None):
            copy = job.transfer
            cancellable = not (copy.cancelled.is_set() or copy.sealed)
            if copy.cancelled.is_set():
                label = "Останавливаю копирование…"
            elif copy.sealed:
                label = "Сверяю копию…"
            else:
                total = copy.before[2][1] if (copy.before and len(copy.before) > 2 and copy.before[2][1]) else 1
                percent = int(100 * copy.copied / total)
                label = f"Сохраняю копию · {percent}%"
        elif job.cancelled.is_set():
            cancellable = False
            label = "Ожидаю завершения запроса для сверки…"
        if label != self.state.waiting_label or cancellable != self.state.waiting_cancellable:
            self.state.waiting_label = label
            self.state.waiting_cancellable = cancellable
            self._sync_windows_waiting()
            self._apply_all()

    def clear_waiting(self) -> None:
        changed = bool(self.state.waiting_label) or self.state.waiting_cancellable
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._waiting_source = "text"
        self._waiting_command = ""
        self._sync_windows_waiting()
        if changed:
            self._apply_all()

    def cancel_background(self) -> None:
        self.cancel_cognitive_voice_turn()
        was_queue = self.is_command_queue_active()
        if self._devtunnel_active and self._devtunnel_cancel_event is not None:
            self._devtunnel_cancel_event.set()
            if was_queue:
                self.cancel_command_queue(reason="Операция отменена владельцем.", source=self._queue_source, speak=False)
            self.state.waiting_cancellable = False
            self.state.waiting_label = "Отменяю операцию DevTunnel…"
            self._sync_windows_waiting()
            self._apply_all()
            return
        job = self.desktop.port.background
        if job and not job.cancelled.is_set():
            self.desktop.cancel_background()
            if was_queue:
                self.cancel_command_queue(reason="Операция отменена владельцем.", source=self._queue_source, speak=False)
                self.state.waiting_cancellable = False
                self.state.waiting_label = "Отменяю операцию…"
                self._sync_windows_waiting()
                self._apply_all()
                return
            self.state.waiting_cancellable = False
            self.state.waiting_label = "Отменяю операцию…"
            self._sync_windows_waiting()
            self._apply_all()
        elif was_queue:
            self.cancel_command_queue(reason="Отменено владельцем.", source=self._queue_source, speak=True)
        else:
            self.clear_waiting()

    def request_interrupt(self) -> None:
        self.cancel_cognitive_voice_turn()
        if self.is_command_queue_active():
            self.cancel_command_queue(reason="Остановлено владельцем.", source=self._queue_source, speak=False)
        super().request_interrupt()

    def stop_recording_modern(self) -> None:
        if self.desktop.starting_capture():
            self.cancel_background()
            return
        if (
            self.desktop.port.recorder.proc
            and not self.desktop.port.finalizing
            and not self.desktop.port.recorder.closing
        ):
            self._run_page_command(
                "останови запись",
                stay_on_page=True,
                source_page=self._last_action_page or "capture",
            )

    def _autosave_recording_if_needed(self, result: dict):
        if not isinstance(result, dict):
            return None
        if result.get("skill") != "STOP_RECORDING" or result.get("status") != "SUCCEEDED":
            return None
        if getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic":
            return None
        if getattr(self.desktop, "smoke", False) or self.desktop.host.closed:
            return None
        try:
            from skynet import recording as skynet_recording

            profile = self.desktop.host.profile
            items = skynet_recording.recordings(profile)
            if not items:
                return None
            rec_path = getattr(self.desktop.port.recorder, "path", None)
            candidate_name = rec_path.name if (rec_path is not None and rec_path.name in items) else items[0]
            source = profile.path / candidate_name
            if not source.is_file():
                return None
            return autosave_user_recording(source)
        except Exception:
            return None

    def on_recording_result(self, result: dict) -> None:
        cmd = self._waiting_command or "Остановка записи"
        src = self._waiting_source
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._waiting_source = "text"
        self._waiting_command = ""
        self._sync_windows_waiting()
        display_result = result
        saved_path = self._autosave_recording_if_needed(result)
        from skynet import voice as skynet_voice

        rec_st = str((result or {}).get("status") or "")
        if saved_path is not None:
            display_result = dict(result)
            display_result["message"] = f"Запись сохранена: {saved_path}"
            display_result["autosaved_path"] = str(saved_path)
            display_result["spoken_phrase"] = AUTOSAVE_RECORDING_SPOKEN
            skynet_voice.trace_log(
                "[ЗАПИСЬ]",
                f"остановка и финализация · статус={rec_st} · автосохранение={saved_path.name}",
            )
            if not self.desktop.smoke:
                self.show_toast("SkynetVS", f"Запись сохранена: {saved_path.name}")
        elif rec_st:
            skynet_voice.trace_log("[ЗАПИСЬ]", f"остановка и финализация · статус={rec_st}")
        outcome = self.commands.interpret_raw(display_result, fallback_command=cmd)
        self._consume_outcome(cmd, outcome, independent=False, source=src)
        wp = getattr(self, "windows_page", None)
        if wp is not None:
            cb = getattr(wp, "on_command_outcome", None)
            if callable(cb):
                cb(cmd, outcome)
            else:
                wp.recording_feedback.setText(outcome.message)
            ref = getattr(wp, "refresh_recordings", None)
            if callable(ref):
                ref()

    def on_background_result(self, result: dict, *, epoch_matches: bool = True) -> None:
        status = result.get("status", "")
        cmd = self._waiting_command or "Фоновая операция"
        src = self._waiting_source
        in_queue = self._queue_state == "waiting_bg"
        if status == "WAITING":
            self._enter_waiting(result, command=cmd, source=src)
            if in_queue:
                self._set_queue_waiting_label()
            self.state.last_result_text = str(result.get("message") or self.state.waiting_label)
            self._apply_all()
            return
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._waiting_source = "text"
        self._waiting_command = ""
        self._sync_windows_waiting()
        if not in_queue and self._waiting_turn_perf is not None:
            self._active_turn_perf = self._waiting_turn_perf
            self._waiting_turn_perf = None
        if not epoch_matches and status in ("ASK", "ANSWER"):
            self._active_turn_perf = None
            self._pending_export_dest_name = ""
            if in_queue:
                step_txt = self._current_queue_step_text() or cmd
                self._stop_queue_on_failure(step_txt, "Состояние сеанса изменилось.")
                return
            self._apply_all()
            return
        outcome = self.commands.interpret_raw(result, fallback_command=cmd)
        if in_queue:
            self._pending_export_dest_name = ""
            step_txt = self._current_queue_step_text() or cmd
            self._handle_queue_step_outcome(step_txt, outcome)
            return
        speak_source = src if epoch_matches else ""
        self._consume_outcome(cmd, outcome, independent=False, source=speak_source)
        bg_skill = str((outcome.raw or {}).get("skill") or (outcome.raw or {}).get("action") or "")
        export_name = self._pending_export_dest_name if bg_skill == "EXPORT_RECORDING" else ""
        if bg_skill == "EXPORT_RECORDING" or self._pending_export_dest_name:
            self._pending_export_dest_name = ""
        if outcome.kind == "completed":
            if bg_skill in ("START_SCREEN_RECORDING", "START_AUDIO_RECORDING"):
                self._trace_recording_started(bg_skill)
            elif bg_skill == "EXPORT_RECORDING":
                from skynet import voice as skynet_voice

                if not export_name:
                    val_raw = (outcome.raw or {}).get("value")
                    if isinstance(val_raw, str) and val_raw.strip():
                        export_name = Path(val_raw.strip()).name
                suffix = f" · файл={export_name}" if export_name else ""
                skynet_voice.trace_log("[ЗАПИСЬ]", f"экспорт записи завершён{suffix}")
        if (
            self.desktop.is_command_window_open()
            and not self.desktop.worker
            and self.desktop.standby
            and not self.desktop._command_window_should_pause()
        ):
            self.desktop.schedule_resume(80)
        wp = getattr(self, "windows_page", None)
        if wp is not None:
            skill = str((outcome.raw or {}).get("skill") or (outcome.raw or {}).get("action") or "")
            capture_related = self._last_action_page == "capture" or skill in (
                "START_SCREEN_RECORDING",
                "START_AUDIO_RECORDING",
                "STOP_RECORDING",
                "EXPORT_RECORDING",
                "TAKE_SCREENSHOT",
                "OPEN_FOLDER",
                "DICTATION_ON",
                "DICTATION_OFF",
            )
            if capture_related:
                cb = getattr(wp, "on_command_outcome", None)
                if callable(cb):
                    cb(cmd, outcome)
                else:
                    wp.recording_feedback.setText(outcome.message)
            if skill in ("START_SCREEN_RECORDING", "START_AUDIO_RECORDING", "STOP_RECORDING", "EXPORT_RECORDING"):
                ref = getattr(wp, "refresh_recordings", None)
                if callable(ref):
                    ref()

    def _on_reminders_mutated(self) -> None:
        if not self.desktop.host.closed:
            try:
                self.desktop.inbox.refresh(self.desktop.host.world.notices())
            except Exception:
                pass
            if hasattr(self, "reminders_page"):
                self.state.unread_count = self.reminders_page.refresh(force=True)
            if hasattr(self, "learning_page"):
                self.learning_page.refresh()
            self._sync_stage_live_data()
            self.desktop.refresh_facts()

    def acknowledge_due_notices(self) -> None:
        if self.desktop.host.closed:
            return
        try:
            notices = self.desktop.host.world.notices()
            due_rows = tuple(r for r in notices if r.status == "due")
        except Exception:
            return
        if not due_rows:
            self.state.unread_count = 0
            self.poll_voice(force=True)
            return
        try:
            self.desktop.host.mark_read(due_rows)
        except Exception:
            return
        acked_uids = {r.uid for r in due_rows}
        self.desktop.announcements = [u for u in self.desktop.announcements if u not in acked_uids]
        try:
            self.desktop.inbox.refresh(self.desktop.host.world.notices())
        except Exception:
            pass
        if hasattr(self, "reminders_page"):
            self.state.unread_count = self.reminders_page.refresh(force=True)
        else:
            self.state.unread_count = 0
        self._after_page_mutation()

    def _configure_local_neural_speech(self) -> None:
        from skynet.nlu.tts_local_v2 import load_voice_prefs, voice_prefs_path

        d = self.desktop
        if d.options.get("voice") == "ruslan":
            d.options["voice"] = "edge"
        prof_path = None if d.host.closed else d.host.profile.path
        vp = load_voice_prefs(prof_path)
        has_vp_file = bool(prof_path is not None and voice_prefs_path(prof_path).is_file())
        d.options["voice_acoustics"] = vp["acoustics"]
        d.options["reply_pace"] = vp["reply_pace"]
        d.options["voice_register"] = str(vp.get("voice_register") or "auto")
        d.options["stt_engine"] = vp["stt_engine"]
        llm_mode = str(vp.get("llm_mode") or "auto_hybrid")
        d.options["llm_mode"] = llm_mode
        llm_ctx_size = int(vp.get("llm_ctx_size", 4096) or 4096)
        d.options["llm_ctx_size"] = llm_ctx_size
        gpu_idle_sec = vp.get("gpu_idle_park_sec", 1200)
        d.options["gpu_idle_park_sec"] = gpu_idle_sec
        live_stream = bool(vp.get("live_streaming_dictation", True))
        d.options["live_streaming_dictation"] = live_stream
        dialogue_fw = bool(vp.get("dialogue_followup_window", True))
        d.options["dialogue_followup_window"] = dialogue_fw
        if not dialogue_fw and getattr(self, "_dialogue_followup_open", False):
            self.close_dialogue_followup_window()
        orb_style = str(vp.get("orb_style") or "salvation_ruby")
        orb_wave = bool(vp.get("orb_voice_wave", True))
        neural_bg = bool(vp.get("stage_neural_bg", True))
        show_hud = bool(vp.get("show_stage_hud", True)) if has_vp_file else bool(d.options.get("show_stage_hud", True))
        d.options["orb_style"] = orb_style
        d.options["orb_voice_wave"] = orb_wave
        d.options["stage_neural_bg"] = neural_bg
        d.options["show_stage_hud"] = show_hud
        eco_battery_mode = bool(vp.get("eco_battery_mode", True))
        d.options["eco_battery_mode"] = eco_battery_mode
        self.state.orb_style = orb_style
        self.state.orb_voice_wave = orb_wave
        self.state.stage_neural_bg = neural_bg
        self.state.show_stage_hud = show_hud
        if hasattr(self, "orb") and hasattr(self.orb, "set_style"):
            self.orb.set_style(orb_style)
        if hasattr(self, "orb") and hasattr(self.orb, "set_voice_wave"):
            self.orb.set_voice_wave(orb_wave)
        is_local = vp.get("engine") != "svetlana_cloud"
        d.options["local_neural_tts"] = is_local
        d.options["modern_female_fallback"] = True
        d.speech.set_local_neural_mode(is_local)
        if hasattr(d.speech, "set_local_stt_mode"):
            d.speech.set_local_stt_mode(vp["stt_engine"], profile_path=prof_path)
        if hasattr(d.speech, "set_gpu_idle_park_sec"):
            from skynet.nlu.vram_governor_v2 import VramGovernorV2

            eff_idle = VramGovernorV2.effective_idle_park_sec(
                gpu_idle_sec if type(gpu_idle_sec) is int else 1200,
                on_battery=bool(self._power_status.get("on_battery", False)),
                eco_battery_mode=eco_battery_mode,
            )
            d.speech.set_gpu_idle_park_sec(eff_idle, async_rpc=True)
            cog = getattr(self, "cognitive_core", None)
            if cog is not None:
                cog.set_mode(llm_mode)
                cog.set_context_size(llm_ctx_size)
                cog.set_idle_park_sec(eff_idle)
        else:
            cog = getattr(self, "cognitive_core", None)
            if cog is not None:
                cog.set_mode(llm_mode)
                cog.set_context_size(llm_ctx_size)
        if hasattr(d.speech, "set_live_streaming_dictation"):
            d.speech.set_live_streaming_dictation(live_stream)
        if hasattr(d.speech, "set_dictation_active_provider"):
            d.speech.set_dictation_active_provider(lambda _h=d.host: (not _h.closed) and bool(_h.dictating()))

    def _configure_local_neural_tts(self) -> None:
        self._configure_local_neural_speech()

    def _maybe_speak(self, raw: dict, fallback_msg: str, *, source: str = "text") -> bool:
        if self._queue_suppress_tts:
            return False
        if not source or not raw:
            return False
        if self.desktop.exiting or self.desktop.host.closed:
            return False
        if not self.desktop.should_speak_result(raw, source=source):
            return False
        from skynet.responses import spoken_reply

        has_spoken_override = "spoken_phrase" in raw
        spoken_override = str(raw.get("spoken_phrase") or "").strip() if has_spoken_override else ""
        ergo = bool(self.desktop.modern_active or getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic")
        self._sync_voice_register_runtime_hints()
        if has_spoken_override:
            phrase = spoken_override
        else:
            phrase = spoken_reply(raw, fallback_msg or str(raw.get("message") or ""), ergonomic=ergo)
        if ergo and not has_spoken_override and not self.desktop.smoke:
            pace = self._effective_reply_pace()
            phrase = self._reply_variants.choose_for_outcome(raw, phrase, ergonomic=True, pace=pace)
        if not str(phrase or "").strip():
            return False
        self.desktop.speak_reply(phrase, skill=raw.get("skill") or raw.get("action"))
        return True

    def _finish_command_window_after_outcome(
        self,
        raw: dict,
        outcome,
        *,
        will_speak: bool,
        reschedule: bool = False,
    ) -> None:
        skill = str(raw.get("skill") or raw.get("action") or "")
        status = str(raw.get("status") or "")
        is_audio_skill = status == "SUCCEEDED" and skill in (
            "MUSIC_PLAY",
            "VOLUME_UP",
            "VOLUME_DOWN",
            "SET_VOLUME",
            "UNMUTE",
        )
        if not will_speak and is_audio_skill:
            self.desktop._command_window_suppress_duck = True
            self.desktop._unduck_after_reply = False
            self.desktop._voice_duck_turn = False
            self.desktop._sync_audio_ducking()
        if (
            self.desktop.host.dictating()
            or skill in ("STOP_LISTEN", "EXIT_SKYNETVS", "RESTART_SKYNETVS")
            or not self.desktop.standby
        ):
            if self.desktop._command_window_open:
                self.desktop.close_command_window(reset_duck=not will_speak)
            return
        if not self.desktop.is_command_window_open():
            return
        if (
            outcome.kind in ("waiting", "decision", "clarification")
            or self.state.has_active_decision()
            or self.state.has_active_clarification()
            or bool(self.state.waiting_label)
            or self.state.pending_dictation is not None
        ):
            self.desktop.pause_command_window()
            return
        if will_speak:
            self.desktop.pause_command_window()
            return
        self.desktop.client.voice.awaiting = None
        self.desktop.reset_command_window_timer()
        if reschedule and not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
            self.desktop.schedule_resume(80)

    def _postprocess_screenshot_outcome(self, outcome):
        raw = getattr(outcome, "raw", None)
        if (
            not isinstance(raw, dict)
            or getattr(outcome, "kind", "") != "completed"
            or raw.get("status") != "SUCCEEDED"
            or raw.get("skill") != "SCREENSHOT"
        ):
            return outcome
        if getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic":
            return outcome
        if getattr(self.desktop, "smoke", False) or self.desktop.host.closed:
            return outcome
        png_name = str(raw.get("value") or "").strip()
        if not png_name:
            return outcome
        src_path = self.desktop.host.profile.path / png_name
        if not src_path.is_file():
            return outcome
        custom_dir = getattr(self.desktop.port, "ergonomic_screenshots_dir", None)
        saved_path = autosave_user_screenshot(src_path, dest_dir=custom_dir)
        copied = copy_screenshot_to_clipboard(saved_path or src_path)
        new_raw = dict(raw)
        if saved_path is not None:
            new_raw["autosaved_screenshot"] = str(saved_path)
            new_raw["screenshots_dir"] = str(saved_path.parent)
            new_raw["clipboard_copied"] = bool(copied)
            if copied:
                new_msg = f"Снимок сохранён и скопирован в буфер обмена: {saved_path}"
                new_raw["spoken_phrase"] = AUTOSAVE_SCREENSHOT_SPOKEN
            else:
                new_msg = f"Снимок сохранён: {saved_path}"
            return dc_replace(outcome, message=new_msg, raw=new_raw)
        if copied:
            new_raw["clipboard_copied"] = True
            new_raw["spoken_phrase"] = AUTOSAVE_SCREENSHOT_SPOKEN
            return dc_replace(outcome, raw=new_raw)
        return outcome

    def _consume_outcome(self, command: str, outcome, *, independent: bool = False, source: str = "text") -> None:
        outcome = self._postprocess_screenshot_outcome(outcome)
        super()._consume_outcome(command, outcome, independent=independent, source=source)

    def _trace_nlu_single(self, text: str, *, source: str = "text", route: str | None = None) -> None:
        from skynet import voice as skynet_voice
        from skynet.language import parse

        clean = " ".join(str(text or "").split()).strip()
        if not clean:
            return
        now_ts = self.desktop.host.ready() if not self.desktop.host.closed else None
        if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic":
            diag = skynet_voice.diagnose_ergonomic_chain_failure(clean, now=now_ts)
            if diag:
                skynet_voice.trace_log(
                    "[NLU / ОЧЕРЕДЬ]",
                    f"вход ({source}): «{clean}» -> цепочка не разбилась: {diag}",
                )
        if route:
            skynet_voice.trace_log(
                "[NLU / ОЧЕРЕДЬ]",
                f"вход ({source}): «{clean}» -> shell-маршрут {route}",
            )
            return
        try:
            intent = parse(clean, now_ts)
            skynet_voice.trace_log(
                "[NLU / ОЧЕРЕДЬ]",
                f"вход ({source}): «{clean}» -> Intent({intent.skill}, {intent.value!r})",
            )
        except Exception as exc:
            skynet_voice.trace_log(
                "[NLU / ОЧЕРЕДЬ]",
                f"вход ({source}): «{clean}» -> ошибка разбора ({type(exc).__name__})",
            )

    def _trace_execution(self, skill: str, status: str, message: str, *, code: str = "") -> None:
        from skynet import voice as skynet_voice

        sk = str(skill or "CMD")
        st = str(status or "")
        cd = str(code or "")
        safe_msg = (
            "IP-адрес скрыт (показан на экране)"
            if sk == "SHOW_IP"
            else " ".join(str(message or "").splitlines()).strip()[:160]
        )
        status_tag = f"{st}: {cd}" if (cd and st in ("DENIED", "REFUSED", "ASK", "UNKNOWN", "FAILED")) else st
        skynet_voice.trace_log(
            "[ИСПОЛНЕНИЕ]",
            f"{sk} · {status_tag} · «{safe_msg}»",
        )

    def effective_voice_register(self, *, local_dt=None) -> str:
        from skynet.nlu.tts_local_v2 import (
            EXPERIMENTAL_VOICE_REGISTER_LOCKED,
            resolve_effective_voice_register_v2,
        )

        if EXPERIMENTAL_VOICE_REGISTER_LOCKED:
            return "day"
        mode = str(self.desktop.options.get("voice_register") or "auto").strip().lower()
        game_active = bool(getattr(self, "_last_gaming_guard_parked", False))
        dt = local_dt if local_dt is not None else getattr(self, "_voice_register_local_dt_override", None)
        return resolve_effective_voice_register_v2(mode, game_active=game_active, local_dt=dt)

    def _sync_voice_register_runtime_hints(self) -> None:
        self.desktop.options["_game_active_hint"] = bool(getattr(self, "_last_gaming_guard_parked", False))
        dt_ovr = getattr(self, "_voice_register_local_dt_override", None)
        if dt_ovr is not None:
            self.desktop.options["_local_dt"] = dt_ovr
        else:
            self.desktop.options.pop("_local_dt", None)

    def _effective_reply_pace(self) -> str:
        if self.effective_voice_register() == "gaming":
            return "gaming"
        return str(self.desktop.options.get("reply_pace") or "auto")

    def _pick_shell_variant(self, category: str, default_phrase: str) -> str:
        """Select a pre-baked ReplyVariantsV2 phrase strictly for live non-smoke ergonomic sessions."""
        self._sync_voice_register_runtime_hints()
        if (
            self.desktop.smoke
            or getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic"
            or not getattr(self.desktop, "modern_active", False)
        ):
            return default_phrase
        pace = self._effective_reply_pace()
        return self._reply_variants.pick(category, pace=pace, fallback=default_phrase)

    def _pick_instant_category_reply(
        self,
        category: str,
        default_phrase: str,
        *,
        cold_fallback_empty: bool = False,
    ) -> str:
        """Select anti-repeat reply for category without waking cold ESpeech PyTorch."""
        from skynet.nlu.reply_variants_v2 import REPLY_CATALOG
        from skynet.profile import tts_cache_dir

        self._sync_voice_register_runtime_hints()
        pace = self._effective_reply_pace()
        opts = self.desktop.options
        voice_opt = str(opts.get("voice", "edge") or "edge")
        is_local_neural = (voice_opt == "edge") and bool(
            opts.get("local_neural_tts", getattr(self.desktop.speech, "_local_neural_mode", False))
        )
        if is_local_neural:
            try:
                eng = self.desktop.speech.local_neural_engine()
                if not eng.is_gpu_active():
                    resolved = self._reply_variants.resolve_pace(pace)
                    bucket = REPLY_CATALOG.get(category) or {}
                    opts_list = bucket.get(resolved) or bucket.get("conversational") or ()
                    ac = str(opts.get("voice_acoustics") or "mainframe_hall")
                    spd = int(opts.get("speed") or 100)
                    disk_dir = None if self.desktop.host.closed else tts_cache_dir(self.desktop.host.profile.path)
                    instant_allowed = tuple(
                        cand
                        for cand in opts_list
                        if eng.lookup_instant(cand, acoustics=ac, speed=spd, disk_dir=disk_dir) is not None
                    )
                    if instant_allowed:
                        return self._reply_variants.pick(
                            category,
                            pace=pace,
                            fallback=instant_allowed[0],
                            allowed=instant_allowed,
                        )
                    return "" if cold_fallback_empty else default_phrase
            except Exception:
                return "" if cold_fallback_empty else default_phrase
        return self._reply_variants.pick(category, pace=pace, fallback=default_phrase)

    def _pick_unrecognized_command_reply(self) -> str:
        """Select anti-repeat reply for unrecognized addressed commands without waking cold ESpeech PyTorch."""
        return self._pick_instant_category_reply(
            "unrecognized_command",
            "Не удалось однозначно разобрать команду.",
        )

    def _pick_help_drawer_reply(self) -> str:
        """Select instant anti-repeat reply for capabilities help drawer without waking cold ESpeech PyTorch."""
        return self._pick_instant_category_reply(
            "help_drawer",
            "Готово, открыла.",
            cold_fallback_empty=True,
        )

    def _pick_open_memory_reply(self) -> str:
        """Select neutral pre-baked `skynet-voice-v1` reply for opening «Что я помню» without waking cold ESpeech."""
        from skynet.profile import tts_cache_dir

        neutral_pool = ("Готово, открыла.", "Открыла.", "Готово.")
        self._sync_voice_register_runtime_hints()
        pace = self._effective_reply_pace()
        opts = self.desktop.options
        voice_opt = str(opts.get("voice", "edge") or "edge")
        is_local_neural = (voice_opt == "edge") and bool(
            opts.get("local_neural_tts", getattr(self.desktop.speech, "_local_neural_mode", False))
        )
        allowed = neutral_pool
        if is_local_neural:
            try:
                eng = self.desktop.speech.local_neural_engine()
                if not eng.is_gpu_active():
                    ac = str(opts.get("voice_acoustics") or "mainframe_hall")
                    spd = int(opts.get("speed") or 100)
                    disk_dir = None if self.desktop.host.closed else tts_cache_dir(self.desktop.host.profile.path)
                    allowed = tuple(
                        cand
                        for cand in neutral_pool
                        if eng.lookup_instant(cand, acoustics=ac, speed=spd, disk_dir=disk_dir) is not None
                    )
                    if not allowed:
                        return ""
            except Exception:
                return ""
        return self._reply_variants.pick(
            "help_drawer",
            pace=pace,
            fallback=allowed[0],
            allowed=allowed,
        )

    @staticmethod
    def _compose_queue_spoken_summary(
        answers: list[str],
        *,
        limit: int = 360,
        tail: str = "Все команды выполнены.",
    ) -> str:
        if not answers:
            return tail[:limit] if len(tail) > limit else tail
        max_body = max(0, int(limit) - len(tail) - 1)
        parts: list[str] = []
        used = 0
        for raw_ans in answers:
            piece = " ".join(str(raw_ans or "").split()).strip()
            if not piece:
                continue
            if not piece.endswith((".", "!", "?", "…")):
                piece += "."
            add_len = len(piece) + (1 if parts else 0)
            if used + add_len <= max_body:
                parts.append(piece)
                used += add_len
            else:
                rem = max_body - used - (1 if parts else 0)
                if rem >= 16:
                    clipped = piece[: rem - 1].rstrip(" ,;:-") + "…"
                    parts.append(clipped)
                break
        if not parts:
            return tail[:limit] if len(tail) > limit else tail
        return " ".join(parts) + " " + tail

    def _spoken_answer_for_queue_step(self, skill: str, raw: dict, fallback_msg: str) -> str:
        if skill not in _QUEUE_READ_SKILLS:
            return ""
        spoken_override = str(raw.get("spoken_phrase") or "").strip() if isinstance(raw, dict) else ""
        if spoken_override:
            return spoken_override
        if isinstance(raw, dict) and raw:
            from skynet.responses import spoken_reply

            ergo = bool(self.desktop.modern_active or getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic")
            return str(spoken_reply(raw, fallback_msg or str(raw.get("message") or ""), ergonomic=ergo) or "").strip()
        return str(fallback_msg or "").strip()

    def _bind_perf_for_tts(self, perf, *, will_speak: bool) -> None:
        """Route a completed turn's TurnPerfTracker either to Speech.play() (TTFA) or immediate silent emit."""
        if perf is None:
            return
        from skynet import voice as skynet_voice

        if will_speak and not self.desktop.smoke:
            skynet_voice.attach_pending_tts_perf(perf)
        else:
            perf.finish_tts(ttfa_ms=0.0, source="без озвучки", wake_ms=0.0)
            perf.emit()

    def _will_speak_shell_phrase(self, phrase: str, *, source: str = "text") -> bool:
        if not phrase or self.desktop.exiting or self.desktop.host.closed:
            return False
        mode = self.desktop.get_spoken_mode()
        return (mode == "always") or (mode == "voice_only" and source == "voice")

    def _on_outcome_consumed(self, command: str, outcome, *, source: str = "text") -> None:
        raw = getattr(outcome, "raw", None) or {}
        if outcome.kind == "waiting":
            if self._active_turn_perf is not None and not self.is_command_queue_active():
                self._waiting_turn_perf = self._active_turn_perf
                self._active_turn_perf = None
            self._enter_waiting(raw, command=command, source=source or "text")
            return
        if self.state.waiting_label:
            self.state.waiting_label = ""
            self.state.waiting_cancellable = False
            self._sync_windows_waiting()
        skill = str(raw.get("skill") or raw.get("action") or "")
        status = str(raw.get("status") or outcome.kind.upper())
        code = str(raw.get("code") or "")
        if not skill and isinstance(raw.get("preview"), dict):
            skill = str(raw["preview"].get("skill") or "")
        trace_status = "REFUSED" if status == "DENIED" else status
        self._trace_execution(skill, trace_status, str(outcome.message or raw.get("message") or ""), code=code)
        turn_perf = None
        if not self.is_command_queue_active() and self._active_turn_perf is not None:
            turn_perf = self._active_turn_perf
            self._active_turn_perf = None
            turn_perf.mark_exec_end(skill=skill)
        if skill.startswith("AUDIO_OUTPUT_"):
            try:
                self.desktop.enumerate_outputs()
            except Exception:
                pass
            if status == "UNKNOWN":
                self._bind_perf_for_tts(turn_perf, will_speak=False)
                return
        if skill in ("START_SCREEN_RECORDING", "START_AUDIO_RECORDING", "STOP_RECORDING", "EXPORT_RECORDING"):
            wp = getattr(self, "windows_page", None)
            if wp is not None:
                cb = getattr(wp, "on_command_outcome", None)
                if callable(cb):
                    cb(command, outcome)
                else:
                    wp.recording_feedback.setText(outcome.message)
                if status == "SUCCEEDED":
                    ref = getattr(wp, "refresh_recordings", None)
                    if callable(ref):
                        ref()
        if status == "LEARNED" or (
            status == "SUCCEEDED"
            and skill in ("CREATE_REMINDER", "CANCEL_REMINDER", "SET_TIMER", "CANCEL_TIMER")
        ):
            self._on_reminders_mutated()
        will_speak = (
            False
            if self._queue_suppress_tts
            else bool(source and raw and self.desktop.should_speak_result(raw, source=source))
        )
        if skill == "DICTATION_MODE_OFF" and status == "SUCCEEDED":
            if hasattr(self.desktop.speech, "close_dictation_session"):
                self.desktop.speech.close_dictation_session()
            if not will_speak:
                self.desktop._sync_audio_ducking()
        if will_speak:
            if status == "SUCCEEDED" and self.desktop.mark_unduck_after_reply(skill):
                pass
            else:
                self.desktop._command_window_suppress_duck = False
                self.desktop._unduck_after_reply = False
        dec = getattr(outcome, "decision", None) if outcome.kind == "decision" else None
        ergo_decision = (
            dec is not None
            and getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
            and dec.code in ("windows", "action", "replace")
            and bool(dec.nonce)
        )
        if ergo_decision and not self._queue_suppress_tts and will_speak and (self.desktop.standby or source == "voice"):
            self.desktop.arm_decision_direct_listen(dec.nonce)
        rem_clar_nonce = ""
        if (
            getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
            and raw.get("status") == "ANSWER"
            and raw.get("skill") == "LIST_REMINDERS"
            and not raw.get("filtered")
        ):
            items = list(raw.get("value") or ())
            if len(items) >= 4:
                from skynet.profile import token as skynet_token
                from skynet.responses import filter_today_reminders

                now_ts = raw.get("clock_now")
                today_items = filter_today_reminders(items, now=now_ts)
                rem_clar_nonce = "ui-rem-" + skynet_token()[:12]
                prompt_txt = (
                    f"Всего напоминаний — {len(items)}, на сегодня — {len(today_items)}. "
                    "Озвучить на сегодня или все?"
                )
                self._reminders_speak_payload = {
                    "nonce": rem_clar_nonce,
                    "items": items,
                    "clock_now": now_ts,
                }
                self.state.pending_clarification = PendingClarification(
                    nonce=rem_clar_nonce,
                    code="reminders_speak",
                    until=float(self.desktop.host.clock() + 60),
                    prompt=prompt_txt,
                    command=command,
                    options=(
                        ("На сегодня", "today"),
                        ("Все", "all"),
                        ("Не озвучивать", "none"),
                    ),
                    hint="Нажмите кнопку или скажите «на сегодня», «все» или «не надо».",
                )
                if will_speak and (self.desktop.standby or source == "voice"):
                    self.desktop.arm_clarify_direct_listen(rem_clar_nonce)
        else:
            self._reminders_speak_payload = None
        if will_speak:
            self._bind_perf_for_tts(turn_perf, will_speak=True)
            spoke_ok = self._maybe_speak(raw, outcome.message, source=source)
            if not spoke_ok and turn_perf is not None:
                from skynet import voice as skynet_voice

                leaked = skynet_voice.take_pending_tts_perf()
                if leaked is turn_perf or not getattr(turn_perf, "_emitted", False):
                    turn_perf.finish_tts(ttfa_ms=0.0, source="без озвучки", wake_ms=0.0)
                    turn_perf.emit()
        else:
            self._bind_perf_for_tts(turn_perf, will_speak=False)
            self._maybe_speak(raw, outcome.message, source=source)
        if ergo_decision and not self._queue_suppress_tts and not will_speak and source == "voice":
            if self.desktop.arm_decision_direct_listen(dec.nonce):
                self.desktop.open_decision_direct_listen()
        elif rem_clar_nonce and not will_speak and source == "voice":
            if self.desktop.arm_clarify_direct_listen(rem_clar_nonce):
                self.desktop.open_clarify_direct_listen()
        self._finish_command_window_after_outcome(raw, outcome, will_speak=will_speak, reschedule=False)

    def _handle_reminders_speak_choice(self, choice_raw: str, *, source: str = "text") -> bool:
        from skynet import voice as skynet_voice
        from skynet.responses import filter_today_reminders, format_reminders_spoken

        clar = self.state.pending_clarification
        if clar is None or clar.code != "reminders_speak":
            return False
        choice = skynet_voice.normalize_reminders_speak_choice(choice_raw)
        if choice not in ("today", "all", "none"):
            return False
        payload = self._reminders_speak_payload
        self._reminders_speak_payload = None
        self.state.pending_clarification = None
        self.desktop._direct_clarify_nonce = None
        items = list((payload or {}).get("items") or ())
        now_ts = (payload or {}).get("clock_now")
        spoken = ""
        if choice == "today":
            today_items = filter_today_reminders(items, now=now_ts)
            spoken = (
                format_reminders_spoken(today_items, now=now_ts, limit=380)
                if today_items
                else "На сегодня напоминаний нет."
            )
        elif choice == "all":
            spoken = format_reminders_spoken(items, now=now_ts, limit=380)
        in_queue = self._queue_state == "paused_clarify"
        mode = self.desktop.get_spoken_mode()
        will_speak = (not in_queue) and bool(spoken) and (mode == "always" or (mode == "voice_only" and source == "voice"))
        if will_speak:
            self.desktop.speak_reply(spoken, skill="LIST_REMINDERS")
        elif not in_queue and self.desktop.is_command_window_open():
            self.desktop.client.voice.awaiting = None
            self.desktop.reset_command_window_timer()
            if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                self.desktop.schedule_resume(80)
        if in_queue:
            step_txt = self._current_queue_step_text() or clar.command
            self._on_queue_step_succeeded(
                step_txt,
                skill="LIST_REMINDERS",
                message=spoken or "Напоминания показаны.",
                spoken_answer=spoken,
            )
            return True
        self.poll_voice(force=True)
        return True

    def _speak_shell_phrase(self, phrase: str, *, source: str = "text", skill: str | None = None) -> bool:
        if not phrase or self.desktop.exiting or self.desktop.host.closed:
            return False
        mode = self.desktop.get_spoken_mode()
        will_speak = (mode == "always") or (mode == "voice_only" and source == "voice")
        if will_speak:
            self.desktop.speak_reply(phrase, skill=skill)
            return True
        return False

    def _maybe_enable_session_recycle(self, text: str) -> bool:
        if (
            self.desktop.smoke
            or getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic"
            or self.desktop.options.get("recycle") is True
            or self._recycle_manually_disabled_in_session
        ):
            return False
        from skynet.language import parse

        is_recycle = False
        try:
            now_ts = self.desktop.host.ready()
            intent = parse(str(text or ""), now_ts)
            is_recycle = intent.skill == "EMPTY_RECYCLE_BIN"
            if not is_recycle:
                from skynet.nlu import canonicalize_ergonomic_command

                canon = canonicalize_ergonomic_command(str(text or ""), now=now_ts)
                is_recycle = canon.kind == "intent" and canon.skill == "EMPTY_RECYCLE_BIN"
        except Exception:
            return False
        if not is_recycle:
            return False
        self.desktop.options["recycle"] = True
        w_classic = self.desktop.widgets.get("recycle")
        if w_classic is not None:
            w_classic.blockSignals(True)
            try:
                w_classic.setChecked(True)
            finally:
                w_classic.blockSignals(False)
        self._sync_settings_control("recycle", True)
        return True

    def _run_folder_shortcut(
        self,
        target: str,
        cmd: str,
        *,
        source: str = "text",
        speak: bool = True,
    ) -> tuple[bool, str]:
        if target == "screenshots":
            custom = getattr(self.desktop.port, "ergonomic_screenshots_dir", None)
            folder = Path(custom) if custom is not None else user_screenshots_dir()
            spoken = "Открываю папку снимков."
            ok_prefix = "Открыта папка снимков"
            err_msg = "Не удалось открыть папку снимков."
        else:
            custom = getattr(self.desktop.port, "ergonomic_export_dir", None)
            folder = Path(custom) if custom is not None else user_recordings_dir()
            spoken = "Открываю папку записей."
            ok_prefix = "Открыта папка записей"
            err_msg = "Не удалось открыть папку записей."
        self.state.last_user_text = cmd
        self.state.blocked_second_request = None
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        self.state.quick_actions = []
        try:
            _check_safe_local_dir(folder)
            folder.mkdir(parents=True, exist_ok=True)
            _check_safe_local_dir(folder)
            os.startfile(str(folder))
        except OSError:
            self.state.last_result_text = err_msg
            self.state.add_journal(cmd, "Ошибка", "err", err_msg, source=source)
            self._trace_execution("OPEN_FOLDER_SHORTCUT", "REFUSED", err_msg, code="folder_open_failed")
            if speak:
                perf = self._active_turn_perf
                self._active_turn_perf = None
                if perf is not None:
                    perf.mark_exec_end(skill="OPEN_FOLDER_SHORTCUT")
                    self._bind_perf_for_tts(perf, will_speak=self._will_speak_shell_phrase(err_msg, source=source))
                self._speak_shell_phrase(err_msg, source=source)
            self.poll_voice(force=True)
            return (False, err_msg)
        msg = f"{ok_prefix}: {folder}"
        self.state.last_result_text = msg
        self.state.add_journal(cmd, "Выполнено", "ok", msg, source=source)
        self._trace_execution("OPEN_FOLDER_SHORTCUT", "SUCCEEDED", msg)
        if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic" and not self.desktop.host.closed:
            self.desktop.host._record_dialogue_context("OPEN_FOLDER_SHORTCUT", target)
        if speak:
            perf = self._active_turn_perf
            self._active_turn_perf = None
            if perf is not None:
                perf.mark_exec_end(skill="OPEN_FOLDER_SHORTCUT")
                self._bind_perf_for_tts(perf, will_speak=self._will_speak_shell_phrase(spoken, source=source))
            will_speak = self._speak_shell_phrase(spoken, source=source)
            if self.desktop.is_command_window_open():
                if will_speak:
                    self.desktop.pause_command_window()
                else:
                    self.desktop.client.voice.awaiting = None
                    self.desktop.reset_command_window_timer()
        self.poll_voice(force=True)
        return (True, msg)

    def _run_time_date_command(
        self,
        target: str,
        cmd: str,
        *,
        source: str = "text",
        speak: bool = True,
    ) -> tuple[bool, str]:
        from skynet import voice as skynet_voice

        now_ts = self.desktop.host.clock() if not self.desktop.host.closed else time.time()
        msg = skynet_voice.format_local_time_date(target, now=now_ts)
        self.state.last_user_text = cmd
        self.state.blocked_second_request = None
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        self.state.quick_actions = []
        self.state.last_result_text = msg
        self.state.add_journal(cmd, "Выполнено", "ok", msg, source=source)
        clock_skill = "CLOCK_TIME" if target == "time" else "CLOCK_DATE"
        self._trace_execution(clock_skill, "SUCCEEDED", msg)
        if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic" and not self.desktop.host.closed:
            self.desktop.host._record_dialogue_context(clock_skill, target, now=now_ts)
        if speak:
            perf = self._active_turn_perf
            self._active_turn_perf = None
            if perf is not None:
                perf.mark_exec_end(skill=clock_skill)
                self._bind_perf_for_tts(perf, will_speak=self._will_speak_shell_phrase(msg, source=source))
            will_speak = self._speak_shell_phrase(msg, source=source)
            if self.desktop.is_command_window_open():
                if will_speak:
                    self.desktop.pause_command_window()
                else:
                    self.desktop.client.voice.awaiting = None
                    self.desktop.reset_command_window_timer()
        self.poll_voice(force=True)
        return (True, msg)

    def _run_help_drawer_command(
        self,
        cmd: str,
        *,
        source: str = "text",
        speak: bool = True,
    ) -> tuple[bool, str]:
        msg = "Открыта шпаргалка возможностей Скайнета (6 разделов, 22 примера)."
        self.state.last_user_text = cmd
        self.state.blocked_second_request = None
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        self.state.quick_actions = []
        self.state.last_result_text = msg
        self.state.add_journal(cmd, "Выполнено", "ok", msg, source=source)
        self._trace_execution("HELP_CAPABILITIES", "SUCCEEDED", msg)
        self.open_expanded("commands")
        self.expanded.open_drawer_mode("help", reset_search=True)
        if speak:
            spoken_reply = self._pick_help_drawer_reply()
            perf = self._active_turn_perf
            self._active_turn_perf = None
            will_want = bool(spoken_reply and self._will_speak_shell_phrase(spoken_reply, source=source))
            if perf is not None:
                perf.mark_exec_end(skill="HELP_CAPABILITIES")
                self._bind_perf_for_tts(perf, will_speak=will_want)
            will_speak = self._speak_shell_phrase(spoken_reply, source=source) if spoken_reply else False
            if self.desktop.is_command_window_open():
                if will_speak:
                    self.desktop.pause_command_window()
                else:
                    self.desktop.client.voice.awaiting = None
                    self.desktop.reset_command_window_timer()
                    if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                        self.desktop.schedule_resume(80)
        self.poll_voice(force=True)
        return (True, msg)

    def open_memory_screen(self) -> None:
        """Open ExpandedWindow directly on LearningPage («Обучение и память») on the «Что я помню» tab."""
        self.open_expanded("learning")
        lp = getattr(self, "learning_page", None)
        if lp is not None and hasattr(lp, "focus_memory_card"):
            lp.focus_memory_card()

    def open_seed_lab_screen(self) -> None:
        """Open ExpandedWindow directly on LearningPage («Обучение и память») on the «Своя сеть · Skynet-Seed» tab."""
        self.open_expanded("learning")
        lp = getattr(self, "learning_page", None)
        if lp is not None and hasattr(lp, "focus_seed_lab_card"):
            lp.focus_seed_lab_card()

    def _open_seed_in_chat(self, seed_id: str = "") -> None:
        cp = getattr(self, "chat_page", None)
        if cp is not None and hasattr(cp, "set_chat_brain_mode"):
            cp.ensure_open()
            cp.set_chat_brain_mode("own_seed", own_seed_id=str(seed_id or ""))
        self.open_expanded("chat")

    def _run_open_seed_lab_screen_command(
        self,
        cmd: str,
        *,
        source: str = "text",
        speak: bool = True,
    ) -> tuple[bool, str]:
        msg = "Открыла лабораторию и дневник взросления «Своя сеть · Skynet-Seed»."
        self.state.last_user_text = cmd
        self.state.blocked_second_request = None
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        self.state.quick_actions = []
        self.state.last_result_text = msg
        self.state.add_journal(cmd, "Skynet-Seed", "ok", msg, source=source)
        self._trace_execution("OPEN_SEED_LAB_SCREEN", "SUCCEEDED", msg)
        self.open_seed_lab_screen()
        if speak:
            spoken_reply = self._pick_open_memory_reply()
            perf = self._active_turn_perf
            self._active_turn_perf = None
            will_want = bool(spoken_reply and self._will_speak_shell_phrase(spoken_reply, source=source))
            if perf is not None:
                perf.mark_exec_end(skill="OPEN_SEED_LAB_SCREEN")
                self._bind_perf_for_tts(perf, will_speak=will_want)
            will_speak = self._speak_shell_phrase(spoken_reply, source=source) if spoken_reply else False
            if self.desktop.is_command_window_open():
                if will_speak:
                    self.desktop.pause_command_window()
                else:
                    self.desktop.client.voice.awaiting = None
                    self.desktop.reset_command_window_timer()
                    if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                        self.desktop.schedule_resume(80)
        self.poll_voice(force=True)
        return (True, msg)

    def _run_open_memory_screen_command(
        self,
        cmd: str,
        *,
        source: str = "text",
        speak: bool = True,
    ) -> tuple[bool, str]:
        from skynet.nlu.cognitive_memory_v2 import CognitiveMemoryStoreV2

        cnt = 0
        if not self.desktop.host.closed:
            try:
                cnt = CognitiveMemoryStoreV2(self.desktop.host.profile.path).count_facts()
            except Exception:
                cnt = 0
        msg = f"Открыла раздел «Что я помню» (сохранено фактов: {cnt})."
        self.state.last_user_text = cmd
        self.state.blocked_second_request = None
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        self.state.quick_actions = []
        self.state.last_result_text = msg
        self.state.add_journal(cmd, "Память Ядра", "ok", msg, source=source)
        self._trace_execution("OPEN_MEMORY_SCREEN", "SUCCEEDED", msg)
        self.open_memory_screen()
        if speak:
            spoken_reply = self._pick_open_memory_reply()
            perf = self._active_turn_perf
            self._active_turn_perf = None
            will_want = bool(spoken_reply and self._will_speak_shell_phrase(spoken_reply, source=source))
            if perf is not None:
                perf.mark_exec_end(skill="OPEN_MEMORY_SCREEN")
                self._bind_perf_for_tts(perf, will_speak=will_want)
            will_speak = self._speak_shell_phrase(spoken_reply, source=source) if spoken_reply else False
            if self.desktop.is_command_window_open():
                if will_speak:
                    self.desktop.pause_command_window()
                else:
                    self.desktop.client.voice.awaiting = None
                    self.desktop.reset_command_window_timer()
                    if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                        self.desktop.schedule_resume(80)
        self.poll_voice(force=True)
        return (True, msg)

    # ------------------------------------------------------------------
    # Multi-Command Pipeline 1.0 (non-blocking sequential queue executor)
    # ------------------------------------------------------------------

    def is_command_queue_active(self) -> bool:
        return bool(self._queue_state and self._queue_steps)

    def _current_queue_step_text(self) -> str:
        if 0 <= self._queue_index < len(self._queue_steps):
            return self._queue_steps[self._queue_index]
        return ""

    def _set_queue_waiting_label(self, suffix: str = "") -> None:
        if not self._queue_steps or self._queue_index < 0:
            return
        idx = min(len(self._queue_steps), self._queue_index + 1)
        total = len(self._queue_steps)
        step_txt = self._current_queue_step_text()
        detail = suffix or step_txt
        self.state.waiting_label = f"Очередь команд · шаг {idx} из {total}: {detail}"
        self.state.waiting_cancellable = True
        self._sync_windows_waiting()

    def _clear_queue_state(self) -> None:
        if self._devtunnel_in_queue and self._devtunnel_cancel_event is not None:
            self._devtunnel_cancel_event.set()
        self._queue_barrier_timer.stop()
        self._queue_step_timer.stop()
        self._queue_steps = []
        self._queue_raw_steps = []
        self._queue_skipped_segments = []
        self._queue_total_segments = 0
        self._queue_stopped_before_focus = False
        self._queue_index = -1
        self._queue_state = ""
        self._queue_completed = []
        self._queue_read_answers = []
        self._queue_screen_answers = []
        self._queue_last_skill = ""
        self._queue_last_message = ""
        self._queue_had_audio_skill = False
        self._queue_current_open_app_code = ""
        self._queue_current_close_app_code = ""
        self._queue_preapproved_close_codes = frozenset()
        self._queue_opened_app_code = ""
        self._queue_barrier_app_code = ""
        self._queue_barrier_deadline = 0.0
        self._queue_suppress_tts = False

    def cancel_command_queue(
        self,
        *,
        reason: str = "Очередь отменена.",
        source: str = "text",
        speak: bool = True,
    ) -> None:
        if not self.is_command_queue_active():
            return
        step_txt = self._current_queue_step_text()
        self._stop_queue_on_failure(
            step_txt or "Очередь команд",
            reason,
            cancelled=True,
            speak=speak,
            source_override=source,
        )

    def start_command_queue(
        self,
        steps: list[str],
        *,
        source: str = "text",
        raw_input: str = "",
        raw_steps: list[str] | None = None,
        skipped_segments: list[str] | tuple[str, ...] = (),
        total_segments: int = 0,
        stopped_before_focus: bool = False,
        segments_meta: list | tuple = (),
        preapproved_close_codes: frozenset[str] | set[str] | tuple[str, ...] = (),
    ) -> None:
        from skynet import voice as skynet_voice

        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return
        clean_steps = [str(s).strip() for s in steps if str(s).strip()]
        clean_skipped = [str(s).strip() for s in skipped_segments if str(s).strip()]
        from skynet.nlu.scenarios_v2 import MAX_SCENARIO_STEPS

        total_n = int(total_segments) if int(total_segments) > 0 else (len(clean_steps) + len(clean_skipped))
        is_partial = bool(clean_skipped or stopped_before_focus)
        if not is_partial and not (2 <= len(clean_steps) <= MAX_SCENARIO_STEPS):
            return
        if is_partial and not (2 <= total_n <= MAX_SCENARIO_STEPS):
            return
        q_perf = self._active_turn_perf
        self._active_turn_perf = None
        self._clear_queue_state()
        self._queue_turn_perf = q_perf
        self._queue_preapproved_close_codes = frozenset(str(c) for c in preapproved_close_codes if str(c))
        self._queue_steps = clean_steps
        self._queue_raw_steps = (
            [str(s).strip() for s in raw_steps]
            if raw_steps is not None and len(raw_steps) == len(clean_steps)
            else list(clean_steps)
        )
        self._queue_skipped_segments = clean_skipped
        self._queue_total_segments = total_n
        self._queue_stopped_before_focus = bool(stopped_before_focus)
        self._queue_index = 0
        self._queue_source = source or "text"
        self._queue_state = "running"

        for seg_info in segments_meta:
            if isinstance(seg_info, tuple) and len(seg_info) >= 6:
                seg_idx, seg_raw, seg_ok, seg_canon, seg_label, seg_blocked = seg_info[:6]
                if seg_ok and seg_blocked:
                    skynet_voice.trace_log(
                        "[NLU / ОЧЕРЕДЬ v2]",
                        f"сегмент #{seg_idx} «{seg_raw}» -> ОСТАНОВЛЕН (защита фокуса после нераспознанного шага)",
                    )
                elif seg_ok:
                    skynet_voice.trace_log(
                        "[NLU / ОЧЕРЕДЬ v2]",
                        f"сегмент #{seg_idx} «{seg_raw}» -> OK (канон «{seg_canon}» · {seg_label})",
                    )
                else:
                    skynet_voice.trace_log(
                        "[NLU / ОЧЕРЕДЬ v2]",
                        f"сегмент #{seg_idx} «{seg_raw}» -> НЕ РАСПОЗНАН",
                    )

        steps_desc = " | ".join(f"{i}. «{s}»" for i, s in enumerate(clean_steps, 1))
        src_txt = str(raw_input or " → ".join(clean_steps)).strip()
        if is_partial:
            skip_desc = ", ".join(f"«{s}»" for s in clean_skipped)
            skynet_voice.trace_log(
                "[NLU / ОЧЕРЕДЬ]",
                f"вход ({self._queue_source}): «{src_txt}» -> частичная очередь ({len(clean_steps)} из {total_n}): "
                f"{steps_desc or 'нет шагов'} · пропущено: {skip_desc}",
            )
        else:
            skynet_voice.trace_log(
                "[NLU / ОЧЕРЕДЬ]",
                f"вход ({self._queue_source}): «{src_txt}» -> очередь {len(clean_steps)} шагов: {steps_desc}",
            )
        self.state.last_user_text = src_txt if is_partial else " → ".join(self._queue_raw_steps)
        self.state.blocked_second_request = None
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        self.state.quick_actions = []
        if self.desktop.is_command_window_open():
            self.desktop.pause_command_window()
        if not clean_steps:
            self._complete_command_queue()
            return
        self._set_queue_waiting_label()
        self._apply_all()
        self._dispatch_current_queue_step()

    def _find_queue_barrier_window(self, app_code: str) -> int | None:
        from skynet import applications as skynet_apps
        from skynet import win32 as skynet_win32

        code = skynet_apps.code_for(str(app_code or ""))
        port = self.desktop.port
        last_open = getattr(port, "last_open", None)
        if (
            isinstance(last_open, tuple)
            and len(last_open) == 2
            and last_open[0] == code
            and last_open[1]
        ):
            target = last_open[1]
            try:
                hwnd = int(target[0])
                if (
                    skynet_win32.same(target)
                    and bool(skynet_win32.u.IsWindowVisible(skynet_win32.PTR(hwnd)))
                    and not bool(skynet_win32.u.IsIconic(skynet_win32.PTR(hwnd)))
                ):
                    return hwnd
            except Exception:
                pass
        try:
            candidates = list(port.close_candidates(code))
        except Exception:
            candidates = []
        for target in candidates:
            try:
                hwnd = int(target[0])
                if (
                    bool(skynet_win32.u.IsWindowVisible(skynet_win32.PTR(hwnd)))
                    and not bool(skynet_win32.u.IsIconic(skynet_win32.PTR(hwnd)))
                ):
                    return hwnd
            except Exception:
                continue
        return None

    def _is_queue_barrier_window_ready(self, hwnd: int, app_code: str) -> bool:
        if app_code != "notepad":
            return True
        try:
            from skynet import win32 as skynet_win32

            if not bool(skynet_win32.u.IsWindow(skynet_win32.PTR(hwnd))):
                return True
            edit_classes = {"richeditd2dpt", "notepadtextbox", "edit"}
            seen_any = [False]
            seen_visible_edit = [False]

            @skynet_win32.callback
            def _visit(child, _):
                seen_any[0] = True
                try:
                    buf = skynet_win32.c.create_unicode_buffer(128)
                    if skynet_win32.u.GetClassNameW(skynet_win32.PTR(child), buf, len(buf)):
                        if buf.value.lower() in edit_classes and bool(
                            skynet_win32.u.IsWindowVisible(skynet_win32.PTR(child))
                        ):
                            seen_visible_edit[0] = True
                            return False
                except Exception:
                    pass
                return True

            skynet_win32.u.EnumChildWindows(skynet_win32.PTR(hwnd), _visit, 0)
            if not seen_any[0]:
                return True
            return seen_visible_edit[0]
        except Exception:
            return True

    def _focus_queue_barrier_window(self, hwnd: int) -> bool:
        from skynet import native as skynet_native

        try:
            u32 = skynet_native._get_send_user32()
            if int(u32.GetForegroundWindow() or 0) == int(hwnd):
                return True
            return bool(u32.SetForegroundWindow(int(hwnd)))
        except Exception:
            return False

    def _start_queue_window_barrier(self, app_code: str) -> None:
        self._queue_state = "barrier"
        self._queue_barrier_app_code = app_code
        self._queue_barrier_deadline = time.monotonic() + 4.0
        self._set_queue_waiting_label()
        self._apply_all()
        self._tick_queue_barrier()
        if self._queue_state == "barrier" and not self._queue_barrier_timer.isActive():
            self._queue_barrier_timer.start()

    def _tick_queue_barrier(self) -> None:
        if self._shut_down or self.desktop.exiting or self.desktop.host.closed or self._queue_state != "barrier":
            self._queue_barrier_timer.stop()
            return
        hwnd = self._find_queue_barrier_window(self._queue_barrier_app_code)
        now_m = time.monotonic()
        if hwnd and self._is_queue_barrier_window_ready(hwnd, self._queue_barrier_app_code):
            focused = self._focus_queue_barrier_window(hwnd)
            if not focused and now_m + 0.5 < self._queue_barrier_deadline:
                return
            self._queue_barrier_timer.stop()
            self._queue_opened_app_code = ""
            self._queue_barrier_app_code = ""
            self._queue_state = "stabilize"
            self._queue_step_timer.start(250)
            return
        if now_m >= self._queue_barrier_deadline:
            self._queue_barrier_timer.stop()
            step_txt = self._current_queue_step_text()
            self._stop_queue_on_failure(step_txt, "Окно приложения не появилось вовремя.")

    def _on_queue_step_timer(self) -> None:
        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return
        if self._queue_state in ("running", "stabilize"):
            self._queue_state = "running"
            self._dispatch_current_queue_step()

    def _dispatch_current_queue_step(self) -> None:
        from skynet import applications as skynet_apps
        from skynet import voice as skynet_voice
        from skynet.language import parse

        if self._shut_down or self.desktop.exiting or self.desktop.host.closed or self._queue_state != "running":
            return
        if not (0 <= self._queue_index < len(self._queue_steps)):
            self._complete_command_queue()
            return
        step_text = self._queue_steps[self._queue_index]
        raw_step = (
            self._queue_raw_steps[self._queue_index]
            if 0 <= self._queue_index < len(self._queue_raw_steps)
            else step_text
        )
        if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic":
            from skynet.nlu import canonicalize_ergonomic_command, needs_current_volume

            if needs_current_volume(raw_step):
                live_vol = skynet_voice._read_live_volume_for_nlu(raw_step)
                refreshed = canonicalize_ergonomic_command(
                    raw_step, now=self.desktop.host.ready(), current_volume=live_vol
                )
                if refreshed.ok:
                    step_text = refreshed.canonical_text
                    self._queue_steps[self._queue_index] = step_text
        self._queue_current_open_app_code = ""
        self._queue_current_close_app_code = ""
        self._set_queue_waiting_label()
        self._apply_all()

        if skynet_voice.normalize_voice_update_command(step_text):
            self._queue_state = "waiting_update"
            self.start_voice_update_check(step_text, source=self._queue_source, in_queue=True)
            return
        folder_target = skynet_voice.normalize_open_folder_shortcut(step_text)
        if folder_target is not None:
            ok, msg = self._run_folder_shortcut(folder_target, step_text, source=self._queue_source, speak=False)
            if ok:
                self._on_queue_step_succeeded(step_text, skill="OPEN_FOLDER_SHORTCUT", message=msg)
            else:
                self._stop_queue_on_failure(step_text, msg)
            return
        clock_target = skynet_voice.normalize_time_date_command(step_text)
        if clock_target is not None:
            ok, msg = self._run_time_date_command(clock_target, step_text, source=self._queue_source, speak=False)
            skill_tag = "CLOCK_TIME" if clock_target == "time" else "CLOCK_DATE"
            if ok:
                self._on_queue_step_succeeded(step_text, skill=skill_tag, message=msg, spoken_answer=msg)
            else:
                self._stop_queue_on_failure(step_text, msg)
            return
        if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic":
            from skynet.nlu.morphology import canonicalize_ergonomic_command

            dt_step = canonicalize_ergonomic_command(step_text, now=self.desktop.host.ready(), use_model=False)
            if dt_step.kind == "shell" and dt_step.shell_kind == "help_drawer":
                ok, msg = self._run_help_drawer_command(step_text, source=self._queue_source, speak=False)
                if ok:
                    self._on_queue_step_succeeded(step_text, skill="HELP_CAPABILITIES", message=msg)
                else:
                    self._stop_queue_on_failure(step_text, msg)
                return
            if dt_step.kind == "shell" and dt_step.shell_kind == "devtunnel":
                self._queue_state = "waiting_devtunnel"
                self.start_devtunnel_command(
                    dt_step.shell_target,
                    step_text,
                    source=self._queue_source,
                    in_queue=True,
                )
                return

        self._maybe_enable_session_recycle(step_text)
        try:
            parsed = parse(step_text, self.desktop.host.ready())
            if parsed.skill == "DENY" and getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic":
                from skynet.nlu.app_atlas import parse_ergonomic_app_command

                dyn_parsed = parse_ergonomic_app_command(step_text)
                if dyn_parsed is not None:
                    parsed = dyn_parsed
            if parsed.skill == "OPEN_APP" and isinstance(parsed.value, str) and parsed.value:
                self._queue_current_open_app_code = skynet_apps.code_for(parsed.value)
            elif parsed.skill == "CLOSE_APP":
                self._queue_current_close_app_code = self._resolve_close_app_intent_code(parsed)
        except Exception:
            self._queue_current_open_app_code = ""
            self._queue_current_close_app_code = ""

        outcome = self.commands.submit_text(step_text)
        self._handle_queue_step_outcome(step_text, outcome)

    def _handle_queue_step_outcome(self, step_text: str, outcome) -> None:
        raw = getattr(outcome, "raw", None) or {}
        if outcome.kind == "waiting":
            self._queue_state = "waiting_bg"
            self._queue_suppress_tts = True
            try:
                self._consume_outcome(step_text, outcome, independent=False, source=self._queue_source)
            finally:
                self._queue_suppress_tts = False
            self._set_queue_waiting_label()
            self._apply_all()
            return
        if outcome.kind == "decision":
            dec_cand = getattr(outcome, "decision", None)
            step_close_code = self._extract_pending_close_code() or self._queue_current_close_app_code
            can_auto_approve_close = bool(
                getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
                and dec_cand is not None
                and dec_cand.skill == "CLOSE_APP"
                and dec_cand.nonce
                and step_close_code
                and step_close_code in self._queue_preapproved_close_codes
                and not self.state.window_choices
            )
            self._queue_state = "paused_ask"
            self.state.waiting_label = ""
            self.state.waiting_cancellable = False
            self._sync_windows_waiting()
            self._queue_suppress_tts = can_auto_approve_close
            try:
                self._consume_outcome(step_text, outcome, independent=False, source=self._queue_source)
            finally:
                self._queue_suppress_tts = False
            dec = self.state.pending_decision
            if (
                can_auto_approve_close
                and dec is not None
                and not dec.resolved
                and dec.skill == "CLOSE_APP"
                and not self.state.window_choices
            ):
                self.approve_decision(dec.nonce, source=self._queue_source)
            return
        if outcome.kind == "clarification":
            self._queue_state = "paused_clarify"
            self.state.waiting_label = ""
            self.state.waiting_cancellable = False
            self._sync_windows_waiting()
            self._queue_suppress_tts = False
            self._consume_outcome(step_text, outcome, independent=False, source=self._queue_source)
            return
        if outcome.kind in ("completed", "submitted"):
            self._queue_suppress_tts = True
            try:
                self._consume_outcome(step_text, outcome, independent=False, source=self._queue_source)
            finally:
                self._queue_suppress_tts = False
            if self.state.pending_clarification is not None:
                self._queue_state = "paused_clarify"
                self.state.waiting_label = ""
                self.state.waiting_cancellable = False
                self._sync_windows_waiting()
                if self.state.pending_clarification.prompt:
                    self._speak_shell_phrase(self.state.pending_clarification.prompt, source=self._queue_source)
                self._apply_all()
                return
            skill = str(raw.get("skill") or raw.get("action") or "")
            step_msg = str(outcome.message or "")
            spoken_ans = self._spoken_answer_for_queue_step(skill, raw, step_msg)
            self._on_queue_step_succeeded(step_text, skill=skill, message=step_msg, spoken_answer=spoken_ans)
            return
        if (
            getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
            and raw.get("code") in ("app_not_open", "already_open")
        ):
            from skynet import voice as skynet_voice

            is_closed = raw.get("code") == "app_not_open"
            skip_note = "уже закрыто" if is_closed else "уже открыто"
            skip_msg = "Уже закрыто — шаг пропущен." if is_closed else "Уже открыто — шаг пропущен."
            skynet_voice.trace_log(
                "[NLU / ОЧЕРЕДЬ]",
                f"пропуск идемпотентного шага «{step_text}» ({skip_note})",
            )
            eff_skill = str(
                raw.get("skill")
                or ("OPEN_APP" if (not is_closed and self._queue_current_open_app_code) else "")
            )
            self._on_queue_step_succeeded(step_text, skill=eff_skill, message=skip_msg)
            return
        self._queue_suppress_tts = True
        try:
            self._consume_outcome(step_text, outcome, independent=False, source=self._queue_source)
        finally:
            self._queue_suppress_tts = False
        spoken_fail = str(raw.get("spoken_message") or "") if raw.get("code") == "app_not_installed" else ""
        self._stop_queue_on_failure(
            step_text,
            str(outcome.message or "Команда не выполнена."),
            spoken_override=spoken_fail or None,
        )

    def _on_queue_step_succeeded(
        self,
        step_text: str,
        *,
        skill: str = "",
        message: str = "",
        spoken_answer: str = "",
    ) -> None:
        from skynet.language import parse

        if not self.is_command_queue_active():
            return
        self._queue_completed.append(step_text)
        self._queue_last_skill = skill
        self._queue_last_message = message
        if skill in _QUEUE_READ_SKILLS:
            clean_screen = " ".join(str(message or "").split()).strip()
            clean_spoken = " ".join(str(spoken_answer or clean_screen).split()).strip()
            if clean_screen:
                self._queue_screen_answers.append(clean_screen)
            if clean_spoken:
                self._queue_read_answers.append(clean_spoken)
        if skill in _QUEUE_AUDIO_UNDUCK_SKILLS:
            self._queue_had_audio_skill = True
        if skill == "OPEN_APP" and self._queue_current_open_app_code:
            self._queue_opened_app_code = self._queue_current_open_app_code
        else:
            self._queue_opened_app_code = ""
        self._queue_current_open_app_code = ""
        self._queue_current_close_app_code = ""
        self._queue_index += 1
        if self._queue_index >= len(self._queue_steps):
            self._complete_command_queue()
            return
        next_step = self._queue_steps[self._queue_index]
        need_barrier = False
        if self._queue_opened_app_code:
            try:
                next_intent = parse(next_step, self.desktop.host.ready())
                need_barrier = next_intent.skill in _QUEUE_BARRIER_SKILLS
            except Exception:
                need_barrier = False
        if need_barrier:
            self._start_queue_window_barrier(self._queue_opened_app_code)
            return
        self._queue_opened_app_code = ""
        self._queue_state = "running"
        self._set_queue_waiting_label()
        self._apply_all()
        self._queue_step_timer.start(0)

    def _complete_command_queue(self) -> None:
        completed = list(self._queue_completed)
        read_answers = list(self._queue_read_answers)
        screen_answers = list(self._queue_screen_answers)
        skipped_segments = list(self._queue_skipped_segments)
        stopped_focus = bool(self._queue_stopped_before_focus)
        total = self._queue_total_segments or len(self._queue_steps) or len(completed)
        source = self._queue_source
        last_skill = self._queue_last_skill
        had_audio = self._queue_had_audio_skill
        q_perf = self._queue_turn_perf
        self._queue_turn_perf = None
        self._clear_queue_state()
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._sync_windows_waiting()
        is_partial = bool(skipped_segments or stopped_focus)
        joined_screen = (
            " ".join(
                ans if ans.endswith((".", "!", "?", "…")) else f"{ans}."
                for ans in screen_answers
            )
            if screen_answers
            else ""
        )
        if is_partial:
            skipped_label = ", ".join(f"«{s}»" for s in skipped_segments) if skipped_segments else "часть команды"
            partial_tail = f"Выполнено команд: {len(completed)} из {total}. Не удалось понять: {skipped_label}."
            summary = f"{joined_screen} {partial_tail}" if joined_screen else partial_tail
            spoken_tail = partial_tail
            j_badge, j_tone = "Выполнено частично", "warn"
            trace_st = "PARTIAL"
        else:
            summary = (
                f"{joined_screen} Все команды выполнены ({len(completed)} из {total})."
                if joined_screen
                else f"Все команды выполнены ({len(completed)} из {total})."
            )
            spoken_tail = "Все команды выполнены."
            j_badge, j_tone = "Очередь выполнена", "ok"
            trace_st = "SUCCEEDED"
        self.state.last_result_text = summary
        self.state.add_journal(
            " → ".join(completed) or "Очередь команд",
            j_badge,
            j_tone,
            summary,
            source=source,
        )
        self._trace_execution("COMMAND_QUEUE", trace_st, summary)
        mode = self.desktop.get_spoken_mode()
        will_speak = (
            last_skill != "MUTE"
            and ((mode == "always") or (mode == "voice_only" and source == "voice"))
        )
        if had_audio:
            if will_speak:
                self.desktop.mark_unduck_after_reply("MUSIC_PLAY")
            else:
                self.desktop._command_window_suppress_duck = True
                self.desktop._unduck_after_reply = False
                self.desktop._voice_duck_turn = False
                self.desktop._sync_audio_ducking()
        if q_perf is not None:
            q_perf.mark_exec_end(skill="COMMAND_QUEUE")
            self._bind_perf_for_tts(q_perf, will_speak=will_speak)
        if will_speak:
            effective_tail = (
                self._pick_shell_variant("queue_done", spoken_tail)
                if spoken_tail == "Все команды выполнены."
                else spoken_tail
            )
            spoken_summary = self._compose_queue_spoken_summary(read_answers, limit=360, tail=effective_tail)
            self.desktop.speak_reply(spoken_summary)
        elif self.desktop.is_command_window_open() and not self.desktop.host.dictating():
            self.desktop.client.voice.awaiting = None
            self.desktop.reset_command_window_timer()
            if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                self.desktop.schedule_resume(80)
        self._apply_all()
        self.poll_voice(force=True)

    def _stop_queue_on_failure(
        self,
        failed_step: str,
        reason: str,
        *,
        cancelled: bool = False,
        speak: bool = True,
        source_override: str | None = None,
        spoken_override: str | None = None,
    ) -> None:
        completed = list(self._queue_completed)
        total = len(self._queue_steps)
        failed_idx = max(1, min(total, self._queue_index + 1)) if total else 1
        source = source_override or self._queue_source
        q_perf = self._queue_turn_perf
        self._queue_turn_perf = None
        self._clear_queue_state()
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._sync_windows_waiting()
        done_part = (
            f"Выполнено: {', '.join(completed)}."
            if completed
            else "Предыдущие шаги не выполнялись."
        )
        stop_part = f"Очередь остановлена на шаге {failed_idx} из {total} («{failed_step}»): {reason}"
        summary = f"{stop_part} {done_part}"
        self.state.last_result_text = summary
        self.state.add_journal(
            failed_step or "Очередь команд",
            "Очередь отменена" if cancelled else "Очередь остановлена",
            "warn",
            summary,
            source=source,
        )
        self._trace_execution("COMMAND_QUEUE", "REFUSED", summary, code="cancelled" if cancelled else "stopped")
        phrase_to_speak = spoken_override or self._pick_shell_variant("queue_stopped", "Очередь остановлена.")
        if q_perf is not None:
            q_perf.mark_exec_end(skill="COMMAND_QUEUE")
            self._bind_perf_for_tts(
                q_perf,
                will_speak=bool(speak and self._will_speak_shell_phrase(phrase_to_speak, source=source)),
            )
        will_speak = speak and self._speak_shell_phrase(phrase_to_speak, source=source)
        if not will_speak and self.desktop.is_command_window_open() and not self.desktop.host.dictating():
            self.desktop.client.voice.awaiting = None
            self.desktop.reset_command_window_timer()
            if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                self.desktop.schedule_resume(80)
        self._apply_all()
        self.poll_voice(force=True)

    def _expire_stale_pending(self) -> bool:
        was_ask = self._queue_state == "paused_ask"
        was_clar = self._queue_state == "paused_clarify"
        expired = super()._expire_stale_pending()
        if expired:
            if not self.state.has_active_clarification():
                self._scenario_confirm_payload = None
            if was_ask and not self.state.has_active_decision():
                step_txt = self._current_queue_step_text()
                self._stop_queue_on_failure(step_txt, "Срок подтверждения истёк.")
            elif was_clar and not self.state.has_active_clarification():
                step_txt = self._current_queue_step_text()
                self._stop_queue_on_failure(step_txt, "Срок уточнения истёк.")
        return expired

    def _speak_update_phrase(self, phrase: str, *, source: str = "text") -> bool:
        if not phrase or self.desktop.exiting or self.desktop.host.closed:
            return False
        mode = self.desktop.get_spoken_mode()
        will_speak = (mode == "always") or (mode == "voice_only" and source == "voice")
        if will_speak:
            self.desktop.speak_reply(phrase)
            return True
        return False

    def _is_recording_active_for_update(self) -> bool:
        rec = self.desktop.port.recorder
        return bool(
            rec.proc
            or self.desktop.starting_capture()
            or self.desktop.port.finalizing
            or rec.closing
        )

    def start_voice_update_check(
        self,
        text: str = "проверь обновления",
        *,
        source: str = "text",
        in_queue: bool = False,
    ) -> None:
        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return
        cmd = str(text or "проверь обновления").strip()
        if self._is_recording_active_for_update():
            msg = "Сначала остановите запись перед обновлением."
            if in_queue and self._queue_state == "waiting_update":
                self._stop_queue_on_failure(cmd, msg)
                return
            self.state.last_user_text = cmd
            self.state.last_result_text = msg
            self.state.add_journal(cmd, "Обновление отклонено", "warn", msg, source=source)
            self._speak_update_phrase(msg, source=source)
            self._apply_all()
            return
        up = self.diagnostics_page.update_panel
        if self._voice_update_state in ("checking", "downloading", "applying") or up.job is not None:
            msg = "Проверка или загрузка обновления уже выполняется."
            if in_queue and self._queue_state == "waiting_update":
                self._stop_queue_on_failure(cmd, msg)
                return
            self.state.last_user_text = cmd
            self.state.last_result_text = msg
            self._apply_all()
            return
        self.state.voice_suggestion = None
        self.state.teachable_phrase = None
        self.state.quick_actions = []
        if self.state.pending_clarification is not None and self.state.pending_clarification.code in (
            "reminders_speak",
            "voice_update_confirm",
            "scenario_close_confirm",
        ):
            self._scenario_confirm_payload = None
            self.state.pending_clarification = None
            self.desktop._direct_clarify_nonce = None
        if self.desktop.is_command_window_open():
            self.desktop.pause_command_window()
        self._voice_update_state = "checking"
        self._voice_update_source = source
        self._voice_update_version = ""
        if not in_queue and self._active_turn_perf is not None:
            self._update_turn_perf = self._active_turn_perf
            self._active_turn_perf = None
            self._update_turn_perf.is_network = True
        self.state.last_user_text = cmd
        if in_queue:
            self._set_queue_waiting_label()
        else:
            self.state.waiting_label = "Проверяю обновления…"
            self.state.waiting_cancellable = False
        self.state.last_result_text = "Проверяю обновления…"
        self._apply_all()
        upd_spoken = self.desktop.get_spoken_mode()
        if upd_spoken == "always" or (upd_spoken == "voice_only" and source == "voice"):
            self._maybe_prewarm_tts_smart(reason="voice_update_check")
        up.start_check()
        self._voice_update_run_id = int(getattr(up, "_job_seq", 0))
        if up.job is None and self._voice_update_state == "checking":
            self._on_voice_update_check_finished(self._voice_update_run_id, False, None, "client_unavailable")

    def _on_voice_update_check_finished(self, run_id: int, ok: bool, rel, err_text: str) -> None:
        if self._voice_update_state != "checking" or (self._voice_update_run_id and run_id != self._voice_update_run_id):
            return
        source = self._voice_update_source
        in_queue = self._queue_state == "waiting_update"
        upd_perf = None
        if not in_queue and self._update_turn_perf is not None:
            upd_perf = self._update_turn_perf
            self._update_turn_perf = None
            upd_perf.mark_exec_end(skill="VOICE_UPDATE_CHECK", is_network=True)
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        cmd = self._current_queue_step_text() if in_queue else (self.state.last_user_text or "Проверка обновлений")
        if not ok or rel is None:
            self._voice_update_state = ""
            msg = "Не удалось проверить обновления."
            self.state.last_result_text = msg
            self.state.update_pending_journal_or_add(cmd, "Ошибка обновления", "warn", msg, source=source)
            if in_queue:
                self._stop_queue_on_failure(cmd, msg)
                return
            self._bind_perf_for_tts(upd_perf, will_speak=self._will_speak_shell_phrase(msg, source=source))
            self._speak_update_phrase(msg, source=source)
            self._apply_all()
            return
        cur_ver, _ch, _port, num_ver = self.diagnostics_page.update_panel._lab_meta()
        if num_ver(rel.version) <= num_ver(cur_ver):
            self._voice_update_state = ""
            msg = f"Установлена актуальная версия {cur_ver}."
            self.state.last_result_text = msg
            self.state.update_pending_journal_or_add(cmd, "Актуальная версия", "ok", msg, source=source)
            if in_queue:
                self._on_queue_step_succeeded(cmd, skill="VOICE_UPDATE_CHECK", message=msg)
                return
            self._bind_perf_for_tts(
                upd_perf,
                will_speak=self._will_speak_shell_phrase("Установлена актуальная версия.", source=source),
            )
            self._speak_update_phrase("Установлена актуальная версия.", source=source)
            self._apply_all()
            return
        if getattr(self.desktop, "lab_link", None) is None:
            self._voice_update_state = ""
            msg = f"Доступно обновление {rel.version} (установка слота доступна в установленном режиме Lab)."
            self.state.last_result_text = msg
            self.state.update_pending_journal_or_add(cmd, "Доступно обновление", "info", msg, source=source)
            if in_queue:
                self._on_queue_step_succeeded(cmd, skill="VOICE_UPDATE_CHECK", message=msg)
                return
            stand_msg = "Доступна новая версия, но сейчас запущен стендовый режим."
            self._bind_perf_for_tts(upd_perf, will_speak=self._will_speak_shell_phrase(stand_msg, source=source))
            self._speak_update_phrase(stand_msg, source=source)
            self._apply_all()
            return
        from skynet.profile import token as skynet_token

        nonce = "ui-upd-" + skynet_token()[:12]
        self._voice_update_state = "confirming"
        self._voice_update_version = str(rel.version)
        if in_queue:
            self._queue_state = "paused_clarify"
        prompt_txt = f"Вышло новое обновление {rel.version}. Запустить обновление?"
        self.state.pending_clarification = PendingClarification(
            nonce=nonce,
            code="voice_update_confirm",
            until=float(self.desktop.host.clock() + 60),
            prompt=prompt_txt,
            command="Обновление SkynetVS",
            options=(
                ("Обновить и перезапустить", "approve"),
                ("Отмена", "reject"),
            ),
            hint="Нажмите «Обновить и перезапустить» или скажите «Да», «Обновляй» или «Отмена».",
        )
        self.state.last_result_text = prompt_txt
        self.state.add_journal(cmd, "Ожидает подтверждения", "warn", prompt_txt, source=source)
        mode = self.desktop.get_spoken_mode()
        will_speak = (mode == "always") or (mode == "voice_only" and source == "voice")
        spoken_prompt = self._resolve_update_spoken_phrase(prompt_txt) if will_speak else prompt_txt
        self._bind_perf_for_tts(upd_perf, will_speak=will_speak)
        if will_speak:
            if self.desktop.standby or source == "voice" or not self.desktop.smoke:
                self.desktop.arm_clarify_direct_listen(nonce)
            self.desktop.speak_reply(spoken_prompt)
        elif self.desktop.standby or source == "voice":
            if self.desktop.arm_clarify_direct_listen(nonce):
                self.desktop.open_clarify_direct_listen(seconds=7)
        self._apply_all()

    def _resolve_update_spoken_phrase(self, exact_prompt: str) -> str:
        """Pick instant LocalPcmCache update announcement (< 100 ms, 0 MiB VRAM) in games or cold daemon."""
        opts = self.desktop.options
        if not (bool(opts.get("local_neural_tts", True)) and opts.get("voice", "edge") == "edge"):
            return exact_prompt
        speech = getattr(self.desktop, "speech", None)
        if speech is None or not hasattr(speech, "local_neural_engine"):
            return exact_prompt
        try:
            from skynet.nlu.tts_local_v2 import UNIVERSAL_UPDATE_ANNOUNCE_PHRASE
            from skynet.profile import tts_cache_dir

            eng = speech.local_neural_engine()
            acoustics = str(opts.get("voice_acoustics") or "mainframe_hall").strip().lower()
            speed = int(opts.get("speed", 100))
            disk_dir = None if self.desktop.host.closed else tts_cache_dir(self.desktop.host.profile.path)

            # 1. Exact version phrase already in LocalPcmCache -> instant playback (~50 ms, 0 MiB VRAM)
            if eng.lookup_instant(exact_prompt, acoustics=acoustics, speed=speed, disk_dir=disk_dir) is not None:
                return exact_prompt

            # 2. Warm on GPU or already ready/parked in RAM outside a heavy game -> speak exact version
            is_gaming = bool(getattr(self, "_last_gaming_guard_parked", False))
            daemon = getattr(eng, "daemon", None)
            daemon_gpu_warm = bool(daemon is not None and daemon.is_gpu_active())
            daemon_ready = bool(
                daemon is not None
                and (daemon.is_ready() if hasattr(daemon, "is_ready") else daemon.is_running())
            )
            if (not is_gaming) and (daemon_gpu_warm or daemon_ready):
                return exact_prompt

            # 3. Fullscreen game active OR daemon still cold/unstarted -> instant universal phrase from LocalPcmCache
            if (
                eng.lookup_instant(
                    UNIVERSAL_UPDATE_ANNOUNCE_PHRASE,
                    acoustics=acoustics,
                    speed=speed,
                    disk_dir=disk_dir,
                )
                is not None
            ):
                return UNIVERSAL_UPDATE_ANNOUNCE_PHRASE
        except Exception:
            pass
        return exact_prompt

    def _handle_voice_update_decision(self, choice_raw: str, *, source: str = "text") -> bool:
        from skynet import voice as skynet_voice

        clar = self.state.pending_clarification
        if clar is None or clar.code != "voice_update_confirm":
            return False
        decision = skynet_voice.normalize_voice_update_decision(choice_raw)
        if decision not in ("approve", "reject"):
            return False
        in_queue = self._queue_state == "paused_clarify"
        step_txt = self._current_queue_step_text() or "Обновление SkynetVS"
        self.state.pending_clarification = None
        self.desktop._direct_clarify_nonce = None
        if decision == "reject":
            self._voice_update_state = ""
            if in_queue:
                self._stop_queue_on_failure(step_txt, "Отменено владельцем.", cancelled=True)
                return True
            self.state.last_result_text = "Отменено."
            self.state.add_journal("Обновление SkynetVS", "Отменено", "warn", "Отменено.", source=source)
            self._speak_update_phrase("Отменено.", source=source)
            self.poll_voice(force=True)
            return True
        if in_queue:
            self._clear_queue_state()
        if self._is_recording_active_for_update():
            self._voice_update_state = ""
            msg = "Сначала остановите запись перед обновлением."
            self.state.last_result_text = msg
            self.state.add_journal("Обновление SkynetVS", "Обновление отклонено", "warn", msg, source=source)
            self._speak_update_phrase(msg, source=source)
            self.poll_voice(force=True)
            return True
        up = self.diagnostics_page.update_panel
        ver = self._voice_update_version or str(getattr(up.offered_release, "version", "") or "")
        self._voice_update_state = "downloading"
        self._voice_update_source = source
        self.state.waiting_label = f"Скачивание обновления {ver} · 0%…" if ver else "Скачивание обновления…"
        self.state.waiting_cancellable = False
        self.state.last_result_text = "Загружаю и устанавливаю обновление."
        self.state.add_journal(
            "Обновление SkynetVS",
            "Скачивание",
            "info",
            f"Запущено скачивание обновления {ver}." if ver else "Запущено скачивание обновления.",
            source=source,
        )
        self._speak_update_phrase("Загружаю и устанавливаю обновление.", source=source)
        self._apply_all()
        up.start_download()
        self._voice_update_run_id = int(getattr(up, "_job_seq", 0))
        if up.job is None and self._voice_update_state == "downloading":
            self._on_voice_update_download_finished(self._voice_update_run_id, False, None, "download_unavailable")
        return True

    def _on_voice_update_download_progress(self, run_id: int, pct: int) -> None:
        if self._voice_update_state != "downloading" or (self._voice_update_run_id and run_id != self._voice_update_run_id):
            return
        ver = self._voice_update_version or str(getattr(self.diagnostics_page.update_panel.offered_release, "version", "") or "")
        label = f"Скачивание обновления {ver} · {int(pct)}%…" if ver else f"Скачивание обновления · {int(pct)}%…"
        if label != self.state.waiting_label:
            self.state.waiting_label = label
            self._apply_all()

    def _on_voice_update_download_finished(self, run_id: int, ok: bool, pkg_path, err_text: str) -> None:
        if self._voice_update_state != "downloading" or (self._voice_update_run_id and run_id != self._voice_update_run_id):
            return
        source = self._voice_update_source
        if not ok or pkg_path is None:
            self._voice_update_state = ""
            self.state.waiting_label = ""
            self.state.waiting_cancellable = False
            msg = "Не удалось скачать обновление."
            self.state.last_result_text = msg
            self.state.add_journal("Обновление SkynetVS", "Ошибка скачивания", "warn", msg, source=source)
            self._speak_update_phrase(msg, source=source)
            if self.desktop.standby and not self.desktop.worker and not self.desktop.exiting:
                self.desktop.schedule_resume(120)
            self._apply_all()
            return
        ver = self._voice_update_version or str(getattr(self.diagnostics_page.update_panel.verified_release, "version", "") or "")
        self._voice_update_state = "applying"
        self.state.waiting_label = (
            f"Устанавливаю обновление {ver} и перезапускаюсь…" if ver else "Устанавливаю обновление…"
        )
        self._apply_all()
        self._voice_update_apply_deadline = time.monotonic() + 5.0
        self._try_apply_voice_update()

    def _try_apply_voice_update(self) -> None:
        if self._voice_update_state != "applying" or self._shut_down or self.desktop.exiting:
            self._voice_update_apply_timer.stop()
            return
        if (
            self.desktop.worker is not None
            and self.desktop.stop_event is not None
            and self.desktop.stop_event.kind in ("speak", "prepare")
            and time.monotonic() < self._voice_update_apply_deadline
        ):
            if not self._voice_update_apply_timer.isActive():
                self._voice_update_apply_timer.start()
            return
        self._voice_update_apply_timer.stop()
        was_standby = bool(self.desktop.standby)
        self._voice_update_was_standby = was_standby
        wrote_state = False
        if was_standby:
            wrote_state = self.desktop.save_restart_state(resume_standby_once=True) is not None
        self.desktop.end_listening()
        self.desktop.pause_audio_for_lock(join_timeout=0.8)
        applied = self.diagnostics_page.update_panel.confirm_and_apply(rollback=False, skip_confirm=True)
        self._voice_update_state = ""
        if applied:
            self.state.waiting_label = "Перезапуск SkynetVS для установки обновления…"
            self.state.last_result_text = "Обновление проверено. Запускаю установку и перезапуск…"
            self.state.add_journal(
                "Обновление SkynetVS",
                "Установка",
                "ok",
                self.state.last_result_text,
                source=self._voice_update_source,
            )
            self._apply_all()
            return
        self._voice_update_was_standby = False
        if wrote_state:
            self.desktop.clear_restart_state()
        if was_standby and not self.desktop.standby and not self.desktop.exiting and not self.desktop.host.closed:
            self.desktop.toggle_standby()
        self.state.waiting_label = ""
        self.state.last_result_text = (
            self.diagnostics_page.update_panel.status_label.text()
            or "Не удалось запустить установку обновления."
        )
        self._apply_all()

    def _on_voice_update_supervisor_refused(self, reply_text: str) -> None:
        """Immediately clear restart banner on Stage, report honest error, speak calmly, and restore standby."""
        if self._shut_down or self.desktop.exiting:
            return
        reason = str(reply_text or "").strip() or "отказ супервизора Lab"
        self._voice_update_state = ""
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        err_msg = f"Не удалось установить обновление: {reason}"
        self.state.last_result_text = err_msg
        src = self._voice_update_source or "voice"
        self.state.add_journal(
            "Обновление SkynetVS",
            "Ошибка установки",
            "warn",
            err_msg,
            source=src,
        )
        if hasattr(self.desktop, "clear_restart_state"):
            try:
                self.desktop.clear_restart_state()
            except Exception:
                pass
        was_standby = bool(getattr(self, "_voice_update_was_standby", False))
        self._voice_update_was_standby = False
        if was_standby and not self.desktop.standby and not self.desktop.exiting and not self.desktop.host.closed:
            self.desktop.toggle_standby()
        self._speak_update_phrase(
            "Не удалось установить обновление. Причина показана на экране.",
            source=src,
        )
        self._apply_all()
        self.poll_voice(force=True)

    def start_devtunnel_command(
        self,
        target: str,
        text: str = "туннель",
        *,
        source: str = "text",
        in_queue: bool = False,
    ) -> None:
        from skynet import voice as skynet_voice
        from skynet.nlu.devtunnel_v2 import auto_import_legacy_profiles_if_empty

        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return
        cmd = str(text or "туннель").strip()
        action, _, raw_prof = str(target or "status").partition(":")
        action = action.strip().lower() or "status"
        prof_name = raw_prof.strip() or None
        if action not in ("start", "stop", "status", "urls"):
            action = "status"

        tunnels_busy = bool(hasattr(self, "tunnels_page") and self.tunnels_page.is_busy())
        if self._devtunnel_active or tunnels_busy:
            msg = "Операция DevTunnel уже выполняется."
            if in_queue and self._queue_state == "waiting_devtunnel":
                self._stop_queue_on_failure(cmd, msg)
                return
            self.state.last_user_text = cmd
            self.state.last_result_text = msg
            self._apply_all()
            return

        prof_path = Path(self.desktop.host.profile.path)
        self._devtunnel_run_id += 1
        run_id = self._devtunnel_run_id
        cancel_ev = threading.Event()
        self._devtunnel_active = True
        self._devtunnel_source = source or "text"
        self._devtunnel_cmd = cmd
        self._devtunnel_action = action
        self._devtunnel_in_queue = bool(in_queue)
        self._devtunnel_cancel_event = cancel_ev
        if not in_queue and self._active_turn_perf is not None:
            self._devtunnel_turn_perf = self._active_turn_perf
            self._active_turn_perf = None
            self._devtunnel_turn_perf.is_network = True

        if not in_queue:
            self.state.voice_suggestion = None
            self.state.teachable_phrase = None
            self.state.quick_actions = []
            self.state.last_user_text = cmd
            if self.desktop.is_command_window_open():
                self.desktop.pause_command_window()

        action_label = {
            "start": "Включаю туннель…",
            "stop": "Выключаю туннель…",
            "status": "Проверяю статус туннеля…",
            "urls": "Получаю адреса туннеля…",
        }[action]
        if in_queue:
            self._set_queue_waiting_label(action_label)
        else:
            self.state.waiting_label = action_label
            self.state.waiting_cancellable = True
        self.state.last_result_text = action_label
        self._sync_windows_waiting()
        self._apply_all()

        skynet_voice.trace_log(
            "[DEVTUNNEL]",
            f"старт ({source}): action={action}, profile={prof_name or 'auto'}, cmd=«{cmd}»",
        )

        mgr = self.tunnels_page.make_manager(prof_path)

        def _worker():
            try:
                _profs, imported_src = auto_import_legacy_profiles_if_empty(prof_path)
                if imported_src is not None:
                    skynet_voice.trace_log(
                        "[DEVTUNNEL]",
                        f"автоимпорт профилей из {imported_src}",
                    )
                if mgr is None:
                    from skynet.nlu.devtunnel_v2 import DevTunnelResult

                    res = DevTunnelResult(
                        ok=False,
                        action=action,
                        error_code="manager_unavailable",
                        message="Менеджер DevTunnel недоступен.",
                        spoken="Менеджер девтуннеля недоступен.",
                    )
                elif action == "start":
                    res = mgr.start_profile(
                        prof_name,
                        auto_login_github=True,
                        on_progress=lambda m: self._devtunnel_bridge.progress.emit(run_id, str(m)),
                        cancel_event=cancel_ev,
                    )
                elif action == "stop":
                    res = mgr.stop_profile(
                        prof_name,
                        on_progress=lambda m: self._devtunnel_bridge.progress.emit(run_id, str(m)),
                        cancel_event=cancel_ev,
                    )
                else:
                    res = mgr.status_profile(prof_name)
            except Exception as exc:
                from skynet.nlu.devtunnel_v2 import DevTunnelResult

                res = DevTunnelResult(
                    ok=False,
                    action=action,
                    error_code="unexpected_error",
                    message=f"Ошибка DevTunnel: {exc}",
                    spoken="Произошла ошибка девтуннеля.",
                )
            self._devtunnel_bridge.finished.emit(run_id, res)

        t = threading.Thread(target=_worker, name="skynet-devtunnel-shell", daemon=True)
        self._devtunnel_thread = t
        t.start()

    def _on_devtunnel_progress(self, run_id: int, message: str) -> None:
        from skynet import voice as skynet_voice

        if not self._devtunnel_active or run_id != self._devtunnel_run_id:
            return
        skynet_voice.trace_log("[DEVTUNNEL]", f"прогресс: {message}")
        if self._devtunnel_in_queue and self._queue_state == "waiting_devtunnel":
            self._set_queue_waiting_label(message)
        else:
            self.state.waiting_label = message
        self.state.last_result_text = message
        self._sync_windows_waiting()
        self._apply_all()

    def _on_devtunnel_finished(self, run_id: int, res) -> None:
        from skynet import voice as skynet_voice

        if run_id != self._devtunnel_run_id:
            return
        self._devtunnel_active = False
        self._devtunnel_cancel_event = None
        source = self._devtunnel_source
        cmd = self._devtunnel_cmd or "DevTunnel"
        action = self._devtunnel_action or "status"
        in_queue = self._devtunnel_in_queue and self._queue_state == "waiting_devtunnel"
        self._devtunnel_in_queue = False

        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._sync_windows_waiting()

        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return

        if hasattr(self, "tunnels_page"):
            try:
                self.tunnels_page.refresh(auto_import=False)
                self.tunnels_page.apply_external_result(res)
            except Exception:
                pass

        skill_tag = {
            "start": "DEVTUNNEL_START",
            "stop": "DEVTUNNEL_STOP",
            "status": "DEVTUNNEL_STATUS",
            "urls": "DEVTUNNEL_URLS",
        }.get(action, "DEVTUNNEL_STATUS")

        if action == "urls" and getattr(res, "ok", False):
            urls = getattr(res, "urls", None) or {}
            if urls:
                lines = [f"Порт {p}: {u}" for p, u in sorted(urls.items())]
                screen_msg = f"Адреса туннеля {res.profile_name}:\n" + "\n".join(lines)
                spoken_msg = "Адреса туннеля показаны на экране."
            else:
                screen_msg = f"Для туннеля {res.profile_name} сейчас нет активных HTTPS-адресов."
                spoken_msg = "Активных адресов туннеля сейчас нет."
        else:
            screen_msg = str(getattr(res, "message", "") or "Операция DevTunnel завершена.")
            spoken_msg = str(getattr(res, "spoken", "") or screen_msg)

        skynet_voice.trace_log(
            "[DEVTUNNEL]",
            f"итог: skill={skill_tag}, ok={getattr(res, 'ok', False)}, "
            f"profile={getattr(res, 'profile_name', '')}, err={getattr(res, 'error_code', '')}, msg=«{screen_msg}»",
        )

        if in_queue:
            if getattr(res, "ok", False):
                self._on_queue_step_succeeded(
                    cmd,
                    skill=skill_tag,
                    message=screen_msg,
                    spoken_answer=spoken_msg if action in ("status", "urls") else "",
                )
            else:
                self._stop_queue_on_failure(cmd, screen_msg)
            return

        ok_flag = bool(getattr(res, "ok", False))
        j_title = "DevTunnel" if ok_flag else "DevTunnel · отказ"
        self.state.last_result_text = screen_msg
        self.state.add_journal(cmd, j_title, "ok" if ok_flag else "warn", screen_msg, source=source)
        dt_perf = self._devtunnel_turn_perf
        self._devtunnel_turn_perf = None
        if dt_perf is not None:
            dt_perf.mark_exec_end(skill="DEVTUNNEL", is_network=True)
            self._bind_perf_for_tts(dt_perf, will_speak=self._will_speak_shell_phrase(spoken_msg, source=source))
        will_speak = self._speak_update_phrase(spoken_msg, source=source)
        if not will_speak and self.desktop.is_command_window_open() and not self.desktop.host.dictating():
            self.desktop.client.voice.awaiting = None
            self.desktop.reset_command_window_timer()
            if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                self.desktop.schedule_resume(80)
        self._apply_all()
        self.poll_voice(force=True)

    def _resolve_close_app_intent_code(self, intent) -> str:
        from skynet import applications as skynet_apps

        if intent is None or getattr(intent, "skill", "") != "CLOSE_APP":
            return ""
        raw_val = ""
        if getattr(intent, "lookup", "") == "alias" and not self.desktop.host.closed:
            try:
                fact = self.desktop.host.memory.resolve(
                    "alias", self.desktop.host.context, str(intent.value or "")
                )
                if fact.state == "unique":
                    raw_val = str(fact.value or "")
            except Exception:
                raw_val = ""
        elif isinstance(getattr(intent, "value", None), str):
            raw_val = intent.value
        if not raw_val:
            return ""
        code = skynet_apps.code_for(raw_val)
        if not code or code.startswith("pin:"):
            return ""
        return code

    def _resolve_step_close_app_code(self, step_text: str, *, now_ts=None) -> str:
        from skynet.language import parse
        from skynet.nlu import canonicalize_ergonomic_command
        from skynet.nlu.app_atlas import parse_ergonomic_app_command

        clean = str(step_text or "").strip()
        if not clean:
            return ""
        intent = parse_ergonomic_app_command(clean)
        if intent is None:
            try:
                direct_intent = parse(clean, now_ts)
            except Exception:
                direct_intent = None
            if direct_intent is not None and direct_intent.skill != "DENY":
                intent = direct_intent
        if intent is None:
            try:
                canon = canonicalize_ergonomic_command(clean, now=now_ts)
            except Exception:
                canon = None
            if canon is not None and canon.kind == "intent" and canon.canonical_text:
                cand_txt = canon.canonical_text
                intent = parse_ergonomic_app_command(cand_txt)
                if intent is None:
                    try:
                        intent = parse(cand_txt, now_ts)
                    except Exception:
                        return ""
            else:
                return ""
        # Strictly CLOSE_APP only — never EMPTY_RECYCLE_BIN, LOCK_SCREEN, or CLOSE_ACTIVE_WINDOW.
        if intent is None or intent.skill != "CLOSE_APP":
            return ""
        return self._resolve_close_app_intent_code(intent)

    @staticmethod
    def _friendly_close_code_title(code: str) -> str:
        from skynet.targets import ITEM

        if code.startswith("dyn:"):
            try:
                from skynet.nlu.app_atlas import dynamic_app_info

                ent, inst = dynamic_app_info(code)
                if inst is not None and inst.title:
                    return str(inst.title)
                if ent is not None and ent.title:
                    return str(ent.title)
            except Exception:
                pass
            return code.removeprefix("dyn:")
        item = ITEM.get(code)
        if isinstance(item, dict) and item.get("title"):
            return str(item["title"])
        return code

    def _extract_pending_close_code(self) -> str:
        pending = getattr(self.desktop.host, "pending", None)
        if (
            not isinstance(pending, tuple)
            or len(pending) < 4
            or pending[2] != "windows"
            or not isinstance(pending[3], tuple)
            or len(pending[3]) < 5
        ):
            return ""
        plan = pending[3][-1]
        if getattr(plan, "skill", "") != "CLOSE_APP":
            return ""
        raw_state = getattr(plan, "state", None)
        if (
            isinstance(raw_state, list)
            and len(raw_state) == 3
            and isinstance(raw_state[0], list)
        ):
            raw_state = raw_state[0]
        if isinstance(raw_state, list) and len(raw_state) >= 2 and isinstance(raw_state[1], str):
            code = raw_state[1]
            return code if (code and not code.startswith("pin:")) else ""
        return ""

    def _launch_personal_scenario(
        self,
        title: str,
        steps: list[str],
        *,
        source: str = "text",
        raw_input: str = "",
    ) -> None:
        from skynet.language import parse
        from skynet.nlu import canonicalize_ergonomic_command, needs_current_volume
        from skynet.nlu.app_atlas import parse_ergonomic_app_command
        from skynet.nlu.scenarios_v2 import MAX_SCENARIO_STEPS
        from skynet.profile import token as skynet_token

        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return
        if getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic":
            return
        raw_clean = [str(s).strip() for s in (steps or ()) if str(s).strip()]
        if not (2 <= len(raw_clean) <= MAX_SCENARIO_STEPS):
            return
        now_ts = self.desktop.host.ready()
        clean_steps: list[str] = []
        for s in raw_clean:
            if needs_current_volume(s) or parse_ergonomic_app_command(s) is not None:
                clean_steps.append(s)
                continue
            try:
                if parse(s, now_ts).skill != "DENY":
                    clean_steps.append(s)
                    continue
            except Exception:
                pass
            try:
                c = canonicalize_ergonomic_command(s, now=now_ts)
                clean_steps.append(c.canonical_text if (c.ok and c.canonical_text) else s)
            except Exception:
                clean_steps.append(s)

        sc_title = str(title or "Сценарий").strip() or "Сценарий"
        eff_raw_input = str(raw_input or f"Сценарий «{sc_title}»").strip()

        close_step_codes: list[str] = []
        open_codes: list[str] = []
        open_labels: list[str] = []
        seen_open: set[str] = set()
        for step_s in clean_steps:
            code = self._resolve_step_close_app_code(step_s, now_ts=now_ts)
            if not code:
                continue
            close_step_codes.append(code)
            try:
                cands = list(self.desktop.port.close_candidates(code))
            except Exception:
                cands = []
            if len(cands) >= 1 and code not in seen_open:
                seen_open.add(code)
                open_codes.append(code)
                open_labels.append(self._friendly_close_code_title(code))

        if (len(close_step_codes) >= 2 and len(open_codes) >= 1) or len(open_codes) >= 2:
            nonce = "ui-sc-" + skynet_token()[:12]
            prompt_txt = (
                f"Выполнить сценарий «{sc_title}» и закрыть: {', '.join(open_labels)}?"
            )
            self._scenario_confirm_payload = {
                "nonce": nonce,
                "title": sc_title,
                "steps": list(clean_steps),
                "raw_steps": list(raw_clean),
                "raw_input": eff_raw_input,
                "source": source or "text",
                "open_codes": tuple(open_codes),
            }
            self.state.voice_suggestion = None
            self.state.teachable_phrase = None
            self.state.quick_actions = []
            self.state.window_choices = ()
            if self.desktop.is_command_window_open():
                self.desktop.pause_command_window()
            self.state.last_user_text = eff_raw_input
            self.state.pending_clarification = PendingClarification(
                nonce=nonce,
                code="scenario_close_confirm",
                until=float(self.desktop.host.clock() + 60),
                prompt=prompt_txt,
                command=eff_raw_input,
                options=(
                    ("Подтвердить сценарий", "approve"),
                    ("Отмена", "reject"),
                ),
                hint="Нажмите «Подтвердить сценарий» или скажите «Да», «Подтверждаю» или «Отмена».",
            )
            self.state.last_result_text = prompt_txt
            self.state.add_journal(eff_raw_input, "Ожидает подтверждения", "warn", prompt_txt, source=source)
            mode = self.desktop.get_spoken_mode()
            will_speak = (mode == "always") or (mode == "voice_only" and source == "voice")
            if will_speak:
                if self.desktop.standby or source == "voice":
                    self.desktop.arm_clarify_direct_listen(nonce)
                self.desktop.speak_reply(prompt_txt)
            elif self.desktop.standby or source == "voice":
                if self.desktop.arm_clarify_direct_listen(nonce):
                    self.desktop.open_clarify_direct_listen(seconds=7)
            self._apply_all()
            return

        self.start_command_queue(
            clean_steps,
            source=source or "text",
            raw_input=eff_raw_input,
            raw_steps=raw_clean,
            total_segments=len(clean_steps),
        )

    def _handle_scenario_close_decision(self, choice_raw: str, *, source: str = "text") -> bool:
        from skynet import voice as skynet_voice

        clar = self.state.pending_clarification
        if clar is None or clar.code != "scenario_close_confirm":
            return False
        decision = skynet_voice.normalize_scenario_close_decision(choice_raw)
        if decision not in ("approve", "reject"):
            return False
        payload = self._scenario_confirm_payload or {}
        self._scenario_confirm_payload = None
        self.state.pending_clarification = None
        self.state.window_choices = ()
        self.desktop._direct_clarify_nonce = None
        sc_title = str(payload.get("title") or "Сценарий")
        raw_input = str(payload.get("raw_input") or clar.command or f"Сценарий «{sc_title}»")
        if decision == "reject":
            self.state.last_result_text = "Отменено."
            self.state.add_journal(raw_input, "Отменено", "warn", "Отменено.", source=source)
            self._trace_execution("SCENARIO_CONFIRM", "REFUSED", "Отменено владельцем.", code="cancelled")
            will_speak = self._speak_shell_phrase(
                self._pick_shell_variant("cancelled", "Отменено."), source=source
            )
            if not will_speak and self.desktop.is_command_window_open() and not self.desktop.host.dictating():
                self.desktop.client.voice.awaiting = None
                self.desktop.reset_command_window_timer()
                if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                    self.desktop.schedule_resume(80)
            self._apply_all()
            self.poll_voice(force=True)
            return True
        clean_steps = list(payload.get("steps") or ())
        raw_steps = list(payload.get("raw_steps") or clean_steps)
        open_codes = frozenset(str(c) for c in (payload.get("open_codes") or ()) if str(c))
        queue_src = source if source == "voice" else str(payload.get("source") or source or "text")
        self.start_command_queue(
            clean_steps,
            source=queue_src,
            raw_input=raw_input,
            raw_steps=raw_steps,
            total_segments=len(clean_steps),
            preapproved_close_codes=open_codes,
        )
        return True

    def _run_personal_scenario(self, title: str, steps: list) -> None:
        from skynet import voice as skynet_voice
        from skynet.nlu import SCENARIO_TRACE_TAG
        from skynet.nlu.scenarios_v2 import MAX_SCENARIO_STEPS

        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return
        if getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic":
            return
        clean_steps = [str(s).strip() for s in (steps or ()) if str(s).strip()]
        if not (2 <= len(clean_steps) <= MAX_SCENARIO_STEPS):
            return
        if self._expire_stale_pending():
            self._apply_all()
        if (
            self.state.has_active_decision()
            or self.state.has_active_clarification()
            or self.is_command_queue_active()
        ):
            note = "Сначала завершите текущую операцию или решение."
            self.state.last_result_text = note
            if hasattr(self, "learning_page") and hasattr(self.learning_page, "scenario_note_label"):
                self.learning_page.scenario_note_label.setText(note)
            self._apply_all()
            return
        sc_title = str(title or "Сценарий").strip()
        skynet_voice.trace_log(
            SCENARIO_TRACE_TAG,
            f"«{sc_title}» (кнопка) -> сценарий «{sc_title}» ({len(clean_steps)} шагов): {'; '.join(clean_steps)}",
        )
        self.open_expanded("commands")
        self._launch_personal_scenario(
            sc_title,
            clean_steps,
            source="text",
            raw_input=f"Сценарий «{sc_title}»",
        )

    def submit_command(self, text: str, card_id: str | None = None) -> None:
        from skynet import voice as skynet_voice
        from skynet.language import parse

        clean = str(text or "").strip()
        if clean:
            self.cancel_cognitive_voice_turn()
        text_perf = skynet_voice.TurnPerfTracker(source="text", command=clean) if clean else None
        t_text_nlu0 = time.perf_counter()
        if (
            self.is_command_queue_active()
            and self._queue_state not in ("paused_ask", "paused_clarify")
            and clean
        ):
            norm_stop = " ".join(clean.lower().replace("ё", "е").strip(" .,!?;:—-").split())
            if norm_stop in _QUEUE_STOP_WORDS or parse(clean).skill in ("STOP_LISTEN", "STOP_TALKING"):
                self.state.draft_text = ""
                if self.desktop.port.background and not self.desktop.port.background.cancelled.is_set():
                    self.desktop.cancel_background()
                self.cancel_command_queue(reason="Остановлено по команде пользователя.", source="text", speak=True)
                return

        clar = self.state.pending_clarification
        if clar is not None and clar.code == "reminders_speak":
            choice = skynet_voice.normalize_reminders_speak_choice(text)
            if choice in ("today", "all", "none"):
                self.state.draft_text = ""
                self._handle_reminders_speak_choice(choice, source="text")
                return
            if self._queue_state == "paused_clarify":
                self._clear_queue_state()
            self._reminders_speak_payload = None
            self.state.pending_clarification = None
            self.desktop._direct_clarify_nonce = None
            super().submit_command(text, card_id=None)
            return
        if clar is not None and clar.code == "voice_update_confirm":
            decision = skynet_voice.normalize_voice_update_decision(text)
            if decision in ("approve", "reject"):
                self.state.draft_text = ""
                self._handle_voice_update_decision(decision, source="text")
                return
            if self._queue_state == "paused_clarify":
                self._clear_queue_state()
            self._voice_update_state = ""
            self.state.pending_clarification = None
            self.desktop._direct_clarify_nonce = None
            super().submit_command(text, card_id=None)
            return
        if clar is not None and clar.code == "scenario_close_confirm":
            decision = skynet_voice.normalize_scenario_close_decision(text)
            if decision in ("approve", "reject"):
                self.state.draft_text = ""
                self._handle_scenario_close_decision(decision, source="text")
                return
            self._scenario_confirm_payload = None
            self.state.pending_clarification = None
            self.desktop._direct_clarify_nonce = None
            super().submit_command(text, card_id=None)
            return
        if self._queue_state == "paused_clarify" and clar is not None and clean:
            self.state.draft_text = ""
            outcome = self.commands.submit_text(clean, reply_nonce=clar.nonce)
            step_txt = self._current_queue_step_text() or clar.command
            self._handle_queue_step_outcome(step_txt, outcome)
            return
        if (
            getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
            and not self.desktop.host.pending
            and not self.desktop.host.dictating()
            and not self.state.has_active_decision()
            and not self.state.has_active_clarification()
            and clean
        ):
            from skynet.nlu import (
                CONTEXT_TRACE_TAG,
                SCENARIO_TRACE_TAG,
                canonicalize_ergonomic_command,
                format_context_trace_v2,
                format_scenario_trace_v2,
                load_scenarios_v2,
                match_personal_scenario_v2,
                resolve_contextual_followup_v2,
                split_ergonomic_chain_v2,
            )

            now_ts = self.desktop.host.ready()
            cur_vol = skynet_voice._read_live_volume_for_nlu(clean)

            # 1. Personal voice scenarios (macros 2..5 steps) stored in runtime-foundation-*
            scenarios = load_scenarios_v2(self.desktop.host.profile.path)
            matched_sc = match_personal_scenario_v2(
                clean, scenarios, active_context=self.desktop.host.context
            )
            if matched_sc is not None:
                skynet_voice.trace_log(
                    SCENARIO_TRACE_TAG, format_scenario_trace_v2(clean, matched_sc)
                )
                if text_perf is not None:
                    text_perf.set_nlu((time.perf_counter() - t_text_nlu0) * 1000.0, command=clean)
                    text_perf.mark_exec_start()
                    self._active_turn_perf = text_perf
                self.state.draft_text = ""
                self._launch_personal_scenario(
                    matched_sc.title,
                    list(matched_sc.steps),
                    source="text",
                    raw_input=clean,
                )
                return

            # 2. Short-term 60-second dialogue context follow-ups (anaphora, ellipsis, corrections)
            dlg_ctx = getattr(self.desktop.host, "dialogue_context", None)
            ctx_snap = dlg_ctx.snapshot(now=now_ts) if dlg_ctx is not None else None
            ctx_cmd = (
                resolve_contextual_followup_v2(
                    clean, dlg_ctx, now=now_ts, current_volume=cur_vol
                )
                if ctx_snap is not None
                else None
            )
            if ctx_cmd is not None and ctx_cmd.ok:
                skynet_voice.trace_log(
                    CONTEXT_TRACE_TAG,
                    format_context_trace_v2(clean, ctx_cmd, ctx_snap.last_skill, ctx_snap.age_s),
                )
                if text_perf is not None:
                    text_perf.set_nlu((time.perf_counter() - t_text_nlu0) * 1000.0, command=clean)
                    text_perf.mark_exec_start()
                    self._active_turn_perf = text_perf
                if ctx_cmd.kind == "shell":
                    if ctx_cmd.shell_kind == "update_check":
                        self._trace_nlu_single(clean, source="text", route="VOICE_UPDATE_CHECK")
                        self.state.draft_text = ""
                        self.start_voice_update_check(clean, source="text")
                        return
                    if ctx_cmd.shell_kind == "folder":
                        self._trace_nlu_single(
                            clean, source="text", route=f"OPEN_FOLDER_SHORTCUT ({ctx_cmd.shell_target})"
                        )
                        self.state.draft_text = ""
                        self._run_folder_shortcut(ctx_cmd.shell_target, clean, source="text", speak=True)
                        return
                    if ctx_cmd.shell_kind == "clock":
                        self._trace_nlu_single(clean, source="text", route=f"CLOCK ({ctx_cmd.shell_target})")
                        self.state.draft_text = ""
                        self._run_time_date_command(ctx_cmd.shell_target, clean, source="text", speak=True)
                        return
                    if ctx_cmd.shell_kind == "help_drawer":
                        self._trace_nlu_single(clean, source="text", route="HELP_CAPABILITIES")
                        self.state.draft_text = ""
                        self._run_help_drawer_command(clean, source="text", speak=True)
                        return
                    if ctx_cmd.shell_kind == "memory_screen":
                        self.state.draft_text = ""
                        if ctx_cmd.shell_target == "seed_lab":
                            self._trace_nlu_single(clean, source="text", route="OPEN_SEED_LAB_SCREEN")
                            self._run_open_seed_lab_screen_command(clean, source="text", speak=True)
                        else:
                            self._trace_nlu_single(clean, source="text", route="OPEN_MEMORY_SCREEN")
                            self._run_open_memory_screen_command(clean, source="text", speak=True)
                        return
                    if ctx_cmd.shell_kind == "devtunnel":
                        self._trace_nlu_single(clean, source="text", route=f"DEVTUNNEL ({ctx_cmd.shell_target})")
                        self.state.draft_text = ""
                        self.start_devtunnel_command(ctx_cmd.shell_target, clean, source="text")
                        return
                if ctx_cmd.kind == "intent":
                    if card_id is not None and card_id != self.state.card_id():
                        return
                    if self._expire_stale_pending() or self._draft_after_expiry:
                        self._draft_after_expiry = ""
                        self.state.draft_text = text
                        self.state.last_result_text += " Черновик сохранён. Проверьте его перед новой отправкой."
                        self._apply_all()
                        return
                    self._maybe_enable_session_recycle(ctx_cmd.canonical_text)
                    self.state.draft_text = ""
                    self.state.last_user_text = clean
                    self.state.blocked_second_request = None
                    self.state.teachable_phrase = None
                    self.state.voice_suggestion = None
                    if self.state.pending_dictation is not None:
                        uid = self.state.pending_dictation.uid
                        self.state.pending_dictation = None
                        voice_obj = getattr(self.commands.client, "voice", None)
                        if voice_obj is not None and hasattr(voice_obj, "discard_preview"):
                            voice_obj.discard_preview(uid)
                    outcome = self.commands.submit_text(ctx_cmd.canonical_text, reply_nonce="")
                    if outcome.kind == "clarify_draft":
                        self.state.draft_text = text
                        self.state.last_result_text = outcome.message
                        self.state.add_journal(clean, "Уточните запрос", "warn", outcome.message)
                        self._apply_all()
                        return
                    self._consume_outcome(clean, outcome, independent=True, source="text")
                    return

            chain_v2 = split_ergonomic_chain_v2(clean, now=now_ts, current_volume=cur_vol)
            if chain_v2.is_chain:
                if text_perf is not None:
                    text_perf.set_nlu((time.perf_counter() - t_text_nlu0) * 1000.0, command=clean)
                    text_perf.mark_exec_start()
                    self._active_turn_perf = text_perf
                self.state.draft_text = ""
                self.start_command_queue(
                    [s.canonical_text for s in chain_v2.executable_steps],
                    source="text",
                    raw_input=clean,
                    raw_steps=[s.raw_text for s in chain_v2.executable_steps],
                    skipped_segments=list(chain_v2.skipped_segments),
                    total_segments=chain_v2.total_segments,
                    stopped_before_focus=chain_v2.stopped_before_focus_step,
                    segments_meta=[
                        (
                            seg.index,
                            seg.raw_text,
                            seg.recognized,
                            seg.command.canonical_text,
                            seg.command.label,
                            seg.blocked_after_unknown,
                        )
                        for seg in chain_v2.segments
                    ],
                )
                return
            canon = canonicalize_ergonomic_command(clean, now=now_ts, current_volume=cur_vol)
            if canon.kind == "shell":
                if text_perf is not None:
                    text_perf.set_nlu((time.perf_counter() - t_text_nlu0) * 1000.0, command=clean)
                    text_perf.mark_exec_start()
                    self._active_turn_perf = text_perf
                if canon.transformed:
                    if canon.reason == "nlu_v2_model":
                        skynet_voice.trace_log(
                            "[NLU v2 · МОДЕЛЬ]",
                            f"«{clean}» -> класс {canon.model_label} "
                            f"(conf={canon.model_conf:.2f}, margin={canon.model_margin:.2f}) "
                            f"-> канон «{canon.canonical_text}» -> {canon.label}",
                        )
                    else:
                        tag = "[NLU v2 · VOSK-ЛЕЧЕНИЕ]" if canon.healed else "[NLU v2]"
                        skynet_voice.trace_log(
                            tag, f"«{clean}» -> канон «{canon.canonical_text}» -> {canon.label}"
                        )
                if canon.shell_kind == "update_check":
                    self._trace_nlu_single(clean, source="text", route="VOICE_UPDATE_CHECK")
                    self.state.draft_text = ""
                    self.start_voice_update_check(clean, source="text")
                    return
                if canon.shell_kind == "folder":
                    self._trace_nlu_single(clean, source="text", route=f"OPEN_FOLDER_SHORTCUT ({canon.shell_target})")
                    self.state.draft_text = ""
                    self._run_folder_shortcut(canon.shell_target, clean, source="text", speak=True)
                    return
                if canon.shell_kind == "clock":
                    self._trace_nlu_single(clean, source="text", route=f"CLOCK ({canon.shell_target})")
                    self.state.draft_text = ""
                    self._run_time_date_command(canon.shell_target, clean, source="text", speak=True)
                    return
                if canon.shell_kind == "help_drawer":
                    self._trace_nlu_single(clean, source="text", route="HELP_CAPABILITIES")
                    self.state.draft_text = ""
                    self._run_help_drawer_command(clean, source="text", speak=True)
                    return
                if canon.shell_kind == "memory_screen":
                    self.state.draft_text = ""
                    if canon.shell_target == "seed_lab":
                        self._trace_nlu_single(clean, source="text", route="OPEN_SEED_LAB_SCREEN")
                        self._run_open_seed_lab_screen_command(clean, source="text", speak=True)
                    else:
                        self._trace_nlu_single(clean, source="text", route="OPEN_MEMORY_SCREEN")
                        self._run_open_memory_screen_command(clean, source="text", speak=True)
                    return
                if canon.shell_kind == "devtunnel":
                    self._trace_nlu_single(clean, source="text", route=f"DEVTUNNEL ({canon.shell_target})")
                    self.state.draft_text = ""
                    self.start_devtunnel_command(canon.shell_target, clean, source="text")
                    return
            if canon.kind == "intent" and canon.transformed and canon.canonical_text != clean:
                if card_id is not None and card_id != self.state.card_id():
                    return
                if self._expire_stale_pending() or self._draft_after_expiry:
                    self._draft_after_expiry = ""
                    self.state.draft_text = text
                    self.state.last_result_text += " Черновик сохранён. Проверьте его перед новой отправкой."
                    self._apply_all()
                    return
                if text_perf is not None:
                    text_perf.set_nlu((time.perf_counter() - t_text_nlu0) * 1000.0, command=clean)
                    text_perf.mark_exec_start()
                    self._active_turn_perf = text_perf
                if canon.reason == "nlu_v2_model":
                    skynet_voice.trace_log(
                        "[NLU v2 · МОДЕЛЬ]",
                        f"«{clean}» -> класс {canon.model_label} "
                        f"(conf={canon.model_conf:.2f}, margin={canon.model_margin:.2f}) "
                        f"-> канон «{canon.canonical_text}» -> {canon.label}",
                    )
                else:
                    tag = "[NLU v2 · VOSK-ЛЕЧЕНИЕ]" if canon.healed else "[NLU v2]"
                    skynet_voice.trace_log(
                        tag, f"«{clean}» -> канон «{canon.canonical_text}» -> {canon.label}"
                    )
                self._maybe_enable_session_recycle(canon.canonical_text)
                self.state.draft_text = ""
                self.state.last_user_text = clean
                self.state.blocked_second_request = None
                self.state.teachable_phrase = None
                self.state.voice_suggestion = None
                if self.state.pending_dictation is not None:
                    uid = self.state.pending_dictation.uid
                    self.state.pending_dictation = None
                    voice_obj = getattr(self.commands.client, "voice", None)
                    if voice_obj is not None and hasattr(voice_obj, "discard_preview"):
                        voice_obj.discard_preview(uid)
                outcome = self.commands.submit_text(canon.canonical_text, reply_nonce="")
                if outcome.kind == "clarify_draft":
                    self.state.draft_text = text
                    self.state.last_result_text = outcome.message
                    self.state.add_journal(clean, "Уточните запрос", "warn", outcome.message)
                    self._apply_all()
                    return
                self._consume_outcome(clean, outcome, independent=True, source="text")
                return

            stripped_text_cmd = str(skynet_voice.address(clean, ergonomic=True) or clean).strip()
            if (
                not self.desktop.host.closed
                and not self.state.has_active_decision()
                and not self.state.has_active_clarification()
                and not self.desktop.host.pending
            ):
                from skynet.nlu.cognitive_memory_v2 import (
                    is_open_memory_screen_command_v2,
                    is_open_seed_lab_screen_command_v2,
                )

                if self._try_handle_speaker_filter_toggle(stripped_text_cmd, source="text"):
                    self.state.draft_text = ""
                    self._apply_all()
                    return
                if is_open_seed_lab_screen_command_v2(stripped_text_cmd):
                    self._trace_nlu_single(clean, source="text", route="OPEN_SEED_LAB_SCREEN")
                    self.state.draft_text = ""
                    self._run_open_seed_lab_screen_command(clean, source="text", speak=True)
                    return
                if is_open_memory_screen_command_v2(stripped_text_cmd):
                    self._trace_nlu_single(clean, source="text", route="OPEN_MEMORY_SCREEN")
                    self.state.draft_text = ""
                    self._run_open_memory_screen_command(clean, source="text", speak=True)
                    return

            cog_allowed = (not self.desktop.smoke) or bool(getattr(self, "_allow_cognitive_in_smoke", False))
            if (
                cog_allowed
                and canon.kind in ("deny", "none")
                and canon.reason != "reminder_invalid"
                and not self.desktop.host.closed
                and not self.state.has_active_decision()
                and not self.state.has_active_clarification()
                and not self.desktop.host.pending
            ):
                from skynet.language import parse as _parse_s1
                from skynet.nlu.app_atlas import parse_ergonomic_app_command as _parse_dyn_app
                from skynet.nlu.self_diag_v2 import (
                    collect_flight_recorder_context_v2,
                    format_offline_self_diagnosis_ru,
                    is_self_diagnosis_query_v2,
                )

                stripped_q = str(skynet_voice.address(clean, ergonomic=True) or clean).strip()
                parsed_s1 = _parse_s1(clean, now_ts)
                parsed_q = _parse_s1(stripped_q, now_ts)
                no_s1_skill = (
                    parsed_s1.skill in ("", "DENY", "UNKNOWN")
                    and parsed_q.skill in ("", "DENY", "UNKNOWN")
                    and _parse_dyn_app(clean) is None
                    and _parse_dyn_app(stripped_q) is None
                    and self.desktop.host.personal(clean).state == "missing"
                    and self.desktop.host.personal(stripped_q).state == "missing"
                )
                from skynet.nlu.cognitive_core_v2 import is_standalone_voice_negation_v2

                body_norm = " ".join(
                    stripped_q.lower().replace("ё", "е").strip(" .,!?;:—–-«»\"'").split()
                )
                is_negation = is_standalone_voice_negation_v2(body_norm)
                is_confirm_token = body_norm in {"да", "нет", "отмена", "подтверждаю", "ок"}
                if no_s1_skill and len(body_norm) >= 4 and not is_negation and not is_confirm_token:
                    if card_id is not None and card_id != self.state.card_id():
                        return
                    if self._try_handle_memory_command(stripped_q, source="text"):
                        self.state.draft_text = ""
                        self._apply_all()
                        return
                    llm_mode = str(self.desktop.options.get("llm_mode") or "auto_hybrid").strip().lower()
                    cog = getattr(self, "cognitive_core", None)
                    cog_ready = bool(llm_mode != "off" and cog is not None and cog.is_available())
                    if is_self_diagnosis_query_v2(stripped_q):
                        self.state.draft_text = ""
                        diag_ctx = collect_flight_recorder_context_v2(
                            self.desktop.host.profile.path,
                            live_hw_snapshot=self._build_live_hw_diag_snapshot(),
                        )
                        if cog_ready:
                            self.start_cognitive_voice_turn(
                                stripped_q,
                                source="text",
                                diag_context=str(diag_ctx.get("sanitized_prompt_context") or ""),
                            )
                            return
                        diag_reply = format_offline_self_diagnosis_ru(diag_ctx, voice_concise=False)
                        self.state.quick_actions = []
                        self.state.voice_suggestion = None
                        self.state.teachable_phrase = None
                        self.state.last_user_text = stripped_q
                        self.state.last_result_text = diag_reply
                        self.state.add_journal(stripped_q, "Самодиагностика", "ok", diag_reply, source="text")
                        if self.desktop.get_spoken_mode() == "always":
                            if self.desktop.is_command_window_open():
                                self.desktop.pause_command_window()
                            self.desktop.speak_reply(
                                format_offline_self_diagnosis_ru(diag_ctx, voice_concise=True)
                            )
                        self._apply_all()
                        return
                    if cog_ready:
                        diag = skynet_voice.diagnose_ergonomic_chain_failure(clean, now=now_ts)
                        if diag:
                            skynet_voice.trace_log(
                                "[NLU / ОЧЕРЕДЬ]",
                                f"вход (text): «{clean}» -> цепочка не разбилась: {diag}",
                            )
                        self.state.draft_text = ""
                        self.start_cognitive_voice_turn(stripped_q, source="text")
                        return
            self._trace_nlu_single(clean, source="text")
            self._maybe_enable_session_recycle(clean)
        elif clean and not self.desktop.host.dictating() and not self.state.has_active_clarification():
            self._trace_nlu_single(clean, source="text")
        if text_perf is not None:
            text_perf.set_nlu((time.perf_counter() - t_text_nlu0) * 1000.0, command=clean)
            text_perf.mark_exec_start()
            self._active_turn_perf = text_perf
        super().submit_command(text, card_id=card_id)

    def answer_clarification(self, reply_text: str, card_id: str) -> None:
        clar = self.state.pending_clarification
        if clar is not None and clar.code == "reminders_speak" and card_id == self.state.card_id():
            self._handle_reminders_speak_choice(reply_text, source="text")
            return
        if clar is not None and clar.code == "voice_update_confirm" and card_id == self.state.card_id():
            self._handle_voice_update_decision(reply_text, source="text")
            return
        if clar is not None and clar.code == "scenario_close_confirm" and card_id == self.state.card_id():
            self._handle_scenario_close_decision(reply_text, source="text")
            return
        if self._queue_state == "paused_clarify" and clar is not None and card_id == self.state.card_id():
            if self._expire_stale_pending():
                return
            outcome = self.commands.submit_text(reply_text, reply_nonce=clar.nonce)
            if self.state.pending_clarification is not clar:
                return
            step_txt = self._current_queue_step_text() or clar.command
            self._handle_queue_step_outcome(step_txt, outcome)
            return
        super().answer_clarification(reply_text, card_id)

    def dismiss_clarification(self, card_id: str) -> None:
        clar = self.state.pending_clarification
        if clar is not None and clar.code == "reminders_speak" and card_id == self.state.card_id():
            self._handle_reminders_speak_choice("none", source="text")
            return
        if clar is not None and clar.code == "voice_update_confirm" and card_id == self.state.card_id():
            self._handle_voice_update_decision("reject", source="text")
            return
        if clar is not None and clar.code == "scenario_close_confirm" and card_id == self.state.card_id():
            self._handle_scenario_close_decision("reject", source="text")
            return
        was_queue = self._queue_state == "paused_clarify"
        step_txt = self._current_queue_step_text() or (clar.command if clar is not None else "")
        super().dismiss_clarification(card_id)
        if was_queue and self.state.pending_clarification is None:
            self._stop_queue_on_failure(step_txt, "Вопрос отменён владельцем.", cancelled=True)

    def notify_voice_status(self, message: str) -> None:
        if message:
            self.state.last_result_text = str(message)
            self.poll_voice(force=True)

    def handle_voice_result(
        self,
        r: dict,
        *,
        raw_result: object = "",
        from_command_window: bool = False,
        from_dialogue_followup: bool = False,
    ) -> None:
        """Modalless Modern UI voice router (zero QMessageBox/QDialog calls)."""
        from skynet import voice as skynet_voice
        from skynet.nlu.cognitive_core_v2 import (
            classify_dialogue_followup_input_v2,
            is_standalone_voice_negation_v2,
        )

        voice_perf = skynet_voice.take_active_voice_perf()
        status = str(r.get("status") or "")
        raw_val = raw_result.text if isinstance(raw_result, skynet_voice.Endpoint) else raw_result
        if isinstance(raw_val, skynet_voice.Readings):
            raw_spoken = str(raw_val.first or "")
        elif isinstance(raw_val, skynet_voice.Disagreement):
            raw_spoken = str(raw_val.small or "")
        elif isinstance(raw_val, str):
            raw_spoken = raw_val
        else:
            raw_spoken = ""
        had_prefix = bool(
            r.get("had_wake_prefix")
            or (raw_spoken and skynet_voice.address(raw_spoken, ergonomic=True) is not None)
        )
        cw_active = bool(from_command_window or self.desktop.is_command_window_open())
        df_active = bool(
            from_dialogue_followup
            or self._current_turn_from_dialogue_followup
            or self.is_dialogue_followup_open()
        )

        if df_active and self._current_gaming_load_level() != "none":
            self.close_dialogue_followup_window()
            df_active = False

        if df_active and had_prefix:
            # Owner spoke explicit «Скайнет, ...» -> exit dialogue followup and process normally!
            self.close_dialogue_followup_window()
            df_active = False

        spk_allowed, spk_role, spk_name = self._evaluate_voice_speaker_gate(
            r,
            raw_spoken=raw_spoken,
            voice_perf=voice_perf,
            raw_result=raw_result,
            cw_active=cw_active,
        )
        if not spk_allowed:
            return
        self._active_voice_speaker_role = spk_role
        self._active_voice_speaker_name = spk_name

        # Triple-Shield Live Dialogue Follow-Up Window (8 s without «Скайнет», strictly zero OS commands!)
        if (
            df_active
            and not had_prefix
            and not self.desktop.host.closed
            and not self.desktop.host.dictating()
            and not self.state.has_active_decision()
            and not self.state.has_active_clarification()
            and not self.desktop.host.pending
        ):
            if status == "WAKE":
                self.close_dialogue_followup_window()
            elif (
                status in ("PROPOSED", "VOICE_COMMAND_CHAIN", "VOICE_SHELL_COMMAND", "VOICE_UPDATE_CHECK")
                or "review" in r
            ):
                # SHIELD 1: Block any OS/system command without explicit «Скайнет» prefix — ZERO review() calls, ZERO TTS!
                if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                    self.desktop.client.voice.discard_preview(r["review"])
                if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                    self.desktop.client.voice.take_correction(r["edit"])
                blocked_txt = str(r.get("text") or raw_spoken or "").strip()
                self.close_dialogue_followup_window()
                skynet_voice.trace_log(
                    "[ЖИВАЯ БЕСЕДА · ЩИТ 1]",
                    f"системная команда без «Скайнет» заблокирована ({status}, 0 review): «{blocked_txt[:100]}»",
                )
                self._apply_all()
                self.poll_voice(force=True)
                return
            else:
                if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                    self.desktop.client.voice.take_correction(r["edit"])
                spoken_df = str(r.get("text") or raw_spoken or "").strip()
                last_u_hist = ""
                last_a_hist = ""
                for h_item in reversed(self._cognitive_voice_history[-6:]):
                    role_h = str(h_item.get("role") or "")
                    content_h = str(h_item.get("content") or "")
                    if not last_a_hist and role_h == "assistant" and content_h:
                        last_a_hist = content_h
                    elif not last_u_hist and role_h == "user" and content_h:
                        last_u_hist = content_h
                    if last_u_hist and last_a_hist:
                        break
                df_kind = classify_dialogue_followup_input_v2(
                    spoken_df,
                    last_user_prompt=last_u_hist,
                    last_assistant_reply=last_a_hist,
                )
                if df_kind in ("close", "noise") or is_standalone_voice_negation_v2(spoken_df):
                    # SHIELD 2: Quietly close live dialogue window on closing phrases or household noise (0 TTS!)
                    self.close_dialogue_followup_window()
                    skynet_voice.trace_log(
                        "[ЖИВАЯ БЕСЕДА · ЩИТ 2]",
                        f"тихое закрытие ({df_kind}, 0 TTS): «{spoken_df[:80]}»",
                    )
                    self._apply_all()
                    self.poll_voice(force=True)
                    return
                llm_mode = str(self.desktop.options.get("llm_mode") or "auto_hybrid").strip().lower()
                cog = getattr(self, "cognitive_core", None)
                cog_allowed = (not self.desktop.smoke) or bool(getattr(self, "_allow_cognitive_in_smoke", False))
                cog_ready = bool(cog_allowed and llm_mode != "off" and cog is not None and cog.is_available())
                if cog_ready:
                    self.pause_dialogue_followup_window()
                    self.start_cognitive_voice_turn(
                        spoken_df,
                        source="voice",
                        speaker_name=spk_name,
                        speaker_role=spk_role,
                    )
                    return
                self.close_dialogue_followup_window()
                self._apply_all()
                self.poll_voice(force=True)
                return

        if status == "WAKE":
            self.desktop.warm_edge_socket_if_ready()
            if cw_active and self.desktop.is_command_window_open():
                self.desktop.client.voice.awaiting = None
                self.desktop.reset_command_window_timer()
                self.poll_voice(force=True)
                return
            self.state.last_result_text = "Слушаю…"
            self.desktop.write("Скайнет", "Слушаю.")
            opened_cw = self.desktop.open_command_window(paused=True)
            will_speak_wake = self.desktop.get_spoken_mode() != "off"
            if voice_perf is not None:
                voice_perf.mark_exec_end(skill="WAKE", exec_ms=0.0)
                self._bind_perf_for_tts(voice_perf, will_speak=will_speak_wake)
            if will_speak_wake:
                self.desktop.say(self._pick_shell_variant("wake", "Слушаю."), ack=True)
            elif opened_cw:
                self.desktop.client.voice.awaiting = None
                self.desktop.reset_command_window_timer()
            if not self.desktop.worker:
                self.desktop.refresh_audio()
            self.poll_voice(force=True)
            return

        if self.state.has_active_decision():
            from skynet import voice as skynet_voice

            dec_cur = self.state.pending_decision
            dec_skill = str(
                r.get("decision_skill")
                or getattr(dec_cur, "skill", "")
                or ""
            )
            uid = r.get("review")
            spoken_text = str(r.get("text") or "").strip()
            norm_fn = getattr(skynet_voice, "normalize_voice_decision", None)
            dec_voice = r.get("decision_voice") or (
                norm_fn(spoken_text, skill=dec_skill) if callable(norm_fn) else None
            )
            if uid and hasattr(self.desktop.client.voice, "discard_preview"):
                self.desktop.client.voice.discard_preview(uid)
            if dec_voice == "approve":
                if spk_role == "guest":
                    self._reply_guest_blocked(spoken_text or "подтверждаю", spk_name, source="voice")
                    return
                self.state.last_user_text = spoken_text or "подтверждаю"
                self.approve_decision(self.state.card_id(), source="voice")
                return
            if dec_voice == "reject":
                self.state.last_user_text = spoken_text or "отмена"
                self.reject_decision(self.state.card_id(), source="voice")
                return
            if raw_result is None:
                self.desktop.stop_audio()
                self.state.last_result_text = "Ошибка устройства или модели распознавания речи."
                self.poll_voice(force=True)
                return
            if status == "DECISION_IGNORED" or spoken_text:
                if dec_skill == "EMPTY_RECYCLE_BIN":
                    hint = getattr(
                        skynet_voice,
                        "RECYCLE_VOICE_CONFIRM_HINT",
                        "Для очистки корзины скажите «Подтверждаю очистку» или «Отмена».",
                    )
                    self.state.last_user_text = spoken_text
                    self.state.last_result_text = hint
                    if self.desktop.get_spoken_mode() != "off":
                        if dec_cur is not None and dec_cur.nonce:
                            self.desktop.arm_decision_direct_listen(dec_cur.nonce, allow_rearm=True)
                        self.desktop.speak_reply(hint, skill="EMPTY_RECYCLE_BIN")
                else:
                    self.state.last_result_text = "Для подтверждения скажите «Да» или «Отмена»."
                self.poll_voice(force=True)
                return
            self.poll_voice(force=True)
            return

        if (
            self.state.pending_clarification is not None
            and self.state.pending_clarification.code == "reminders_speak"
        ):
            if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                self.desktop.client.voice.discard_preview(r["review"])
            if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                self.desktop.client.voice.take_correction(r["edit"])
            spoken_text = str(r.get("text") or raw_spoken or "").strip()
            choice = skynet_voice.normalize_reminders_speak_choice(spoken_text)
            if choice in ("today", "all", "none"):
                self.state.last_user_text = spoken_text
                self._handle_reminders_speak_choice(choice, source="voice")
                return
            if raw_result is None:
                self.desktop.stop_audio()
                self.state.last_result_text = "Ошибка устройства или модели распознавания речи."
                self.poll_voice(force=True)
                return
            self.poll_voice(force=True)
            return

        if (
            self.state.pending_clarification is not None
            and self.state.pending_clarification.code == "voice_update_confirm"
        ):
            if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                self.desktop.client.voice.discard_preview(r["review"])
            if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                self.desktop.client.voice.take_correction(r["edit"])
            spoken_text = str(r.get("text") or raw_spoken or "").strip()
            decision = skynet_voice.normalize_voice_update_decision(spoken_text)
            if decision in ("approve", "reject"):
                if decision == "approve" and spk_role == "guest":
                    self._reply_guest_blocked(spoken_text or "да", spk_name, source="voice")
                    return
                self.state.last_user_text = spoken_text
                self._handle_voice_update_decision(decision, source="voice")
                return
            if raw_result is None:
                self.desktop.stop_audio()
                self.state.last_result_text = "Ошибка устройства или модели распознавания речи."
                self.poll_voice(force=True)
                return
            self.poll_voice(force=True)
            return

        if (
            self.state.pending_clarification is not None
            and self.state.pending_clarification.code == "scenario_close_confirm"
        ):
            if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                self.desktop.client.voice.discard_preview(r["review"])
            if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                self.desktop.client.voice.take_correction(r["edit"])
            spoken_text = str(r.get("text") or raw_spoken or "").strip()
            decision = skynet_voice.normalize_scenario_close_decision(spoken_text)
            if decision in ("approve", "reject"):
                if decision == "approve" and spk_role == "guest":
                    self._reply_guest_blocked(spoken_text or "да", spk_name, source="voice")
                    return
                self.state.last_user_text = spoken_text
                self._handle_scenario_close_decision(decision, source="voice")
                return
            if raw_result is None:
                self.desktop.stop_audio()
                self.state.last_result_text = "Ошибка устройства или модели распознавания речи."
                self.poll_voice(force=True)
                return
            self.poll_voice(force=True)
            return

        if status == "VOICE_COMMAND_CHAIN":
            steps = list(r.get("steps") or ())
            if spk_role == "guest" and any(self._is_text_guest_restricted(st) for st in steps):
                self._reply_guest_blocked(
                    str(r.get("text") or raw_spoken or "").strip() or "цепочка команд",
                    spk_name,
                    source="voice",
                )
                return
            skipped = list(r.get("skipped") or ())
            total_segs = int(r.get("total_segments") or 0)
            stopped_focus = bool(r.get("stopped_before_focus_step", False))
            sc_title = str(r.get("scenario_title") or "").strip()
            sc_id = str(r.get("scenario_id") or "").strip()
            if voice_perf is not None:
                voice_perf.mark_exec_start(command=str(r.get("text") or raw_spoken or "").strip())
                self._active_turn_perf = voice_perf
            if (sc_id or sc_title) and len(steps) >= 2 and not skipped and not stopped_focus:
                self._launch_personal_scenario(
                    sc_title or "Сценарий",
                    steps,
                    source="voice",
                    raw_input=str(r.get("text") or raw_spoken or "").strip(),
                )
                return
            if len(steps) >= 2 or skipped or stopped_focus:
                self.start_command_queue(
                    steps,
                    source="voice",
                    raw_input=str(r.get("text") or raw_spoken or "").strip(),
                    raw_steps=list(r.get("raw_steps") or ()) or None,
                    skipped_segments=skipped,
                    total_segments=total_segs,
                    stopped_before_focus=stopped_focus,
                    segments_meta=list(r.get("segments") or ()),
                )
                return

        if status == "VOICE_SHELL_COMMAND":
            kind = str(r.get("kind") or "")
            target = str(r.get("target") or "")
            spoken_cmd = str(r.get("text") or raw_spoken or "").strip()
            if voice_perf is not None:
                voice_perf.mark_exec_start(command=spoken_cmd)
                self._active_turn_perf = voice_perf
            if kind == "folder" and target in ("screenshots", "recordings"):
                self._trace_nlu_single(spoken_cmd, source="voice", route=f"OPEN_FOLDER_SHORTCUT ({target})")
                self._run_folder_shortcut(target, spoken_cmd, source="voice", speak=True)
                return
            if kind == "clock" and target in ("time", "date"):
                self._trace_nlu_single(spoken_cmd, source="voice", route=f"CLOCK ({target})")
                self._run_time_date_command(target, spoken_cmd, source="voice", speak=True)
                return
            if kind == "help_drawer":
                self._trace_nlu_single(spoken_cmd, source="voice", route="HELP_CAPABILITIES")
                self._run_help_drawer_command(spoken_cmd, source="voice", speak=True)
                return
            if kind == "memory_screen":
                if target == "seed_lab":
                    self._trace_nlu_single(spoken_cmd, source="voice", route="OPEN_SEED_LAB_SCREEN")
                    self._run_open_seed_lab_screen_command(spoken_cmd, source="voice", speak=True)
                else:
                    self._trace_nlu_single(spoken_cmd, source="voice", route="OPEN_MEMORY_SCREEN")
                    self._run_open_memory_screen_command(spoken_cmd, source="voice", speak=True)
                return
            if kind == "devtunnel" and target:
                if spk_role == "guest":
                    self._reply_guest_blocked(spoken_cmd, spk_name, source="voice")
                    return
                self._trace_nlu_single(spoken_cmd, source="voice", route=f"DEVTUNNEL ({target})")
                self.start_devtunnel_command(target, spoken_cmd, source="voice")
                return

        if status == "VOICE_UPDATE_CHECK":
            upd_cmd = str(r.get("text") or raw_spoken or "проверь обновления")
            if spk_role == "guest":
                self._reply_guest_blocked(upd_cmd, spk_name, source="voice")
                return
            if voice_perf is not None:
                voice_perf.mark_exec_start(command=upd_cmd, is_network=True)
                self._active_turn_perf = voice_perf
            self._trace_nlu_single(upd_cmd, source="voice", route="VOICE_UPDATE_CHECK")
            self.start_voice_update_check(upd_cmd, source="voice")
            return

        if self.is_command_queue_active() and self._queue_state not in ("paused_ask", "paused_clarify"):
            spoken_stop = str(r.get("text") or raw_spoken or "").strip()
            norm_stop = " ".join(spoken_stop.lower().replace("ё", "е").strip(" .,!?;:—-").split())
            if norm_stop in _QUEUE_STOP_WORDS:
                if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                    self.desktop.client.voice.discard_preview(r["review"])
                if self.desktop.port.background and not self.desktop.port.background.cancelled.is_set():
                    self.desktop.cancel_background()
                self.cancel_command_queue(reason="Остановлено голосовой командой.", source="voice", speak=True)
                return

        if (
            cw_active
            and not self.desktop.host.dictating()
            and not self.state.has_active_clarification()
            and not self.desktop.host.pending
        ):
            spoken_candidate = str(r.get("text") or raw_spoken or "").strip()
            close_kind = skynet_voice.normalize_command_window_close(spoken_candidate)
            if close_kind in ("thanks", "close"):
                if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                    self.desktop.client.voice.discard_preview(r["review"])
                if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                    self.desktop.client.voice.take_correction(r["edit"])
                will_say_thanks = close_kind == "thanks" and self.desktop.get_spoken_mode() != "off"
                self._cw_verified_speaker = None
                self.desktop.close_command_window(reset_duck=not will_say_thanks)
                self.state.last_user_text = spoken_candidate
                self.state.voice_suggestion = None
                self.state.teachable_phrase = None
                if close_kind == "thanks":
                    self.state.last_result_text = "Пожалуйста."
                    self.state.add_journal(spoken_candidate, "Окно закрыто", "ok", "Пожалуйста.", source="voice")
                    if will_say_thanks:
                        self.desktop.speak_reply(self._pick_shell_variant("thanks", "Пожалуйста."))
                else:
                    self.state.last_result_text = "Окно команд закрыто. Жду обращения «Скайнет»."
                    self.state.add_journal(
                        spoken_candidate,
                        "Окно закрыто",
                        "ok",
                        "Окно команд закрыто. Жду обращения «Скайнет».",
                        source="voice",
                    )
                self.poll_voice(force=True)
                return

        if status == "DRAFT" and cw_active and not had_prefix:
            if self.desktop.is_command_window_open():
                self.desktop._advance_command_window_clock()
                if self.desktop._command_window_remaining <= 0.25:
                    self.desktop.close_command_window(reset_duck=True)
            self.poll_voice(force=True)
            return

        if status in ("CORRECTION", "DISAGREEMENT", "DRAFT"):
            self.state.quick_actions = []
            recognized = str(r.get("text") or "").strip()
            suggestion = str(r.get("suggestion") or "").strip()
            edit_ticket = str(r.get("edit") or "")
            tp = self._is_phrase_teachable(recognized) if status == "DRAFT" else None
            self.state.teachable_phrase = tp
            self.state.voice_suggestion = VoiceSuggestion(
                kind=status,
                recognized=recognized,
                suggestion=suggestion,
                edit_ticket=edit_ticket,
                can_teach=(tp is not None),
            )
            self.state.last_user_text = recognized
            if status == "CORRECTION":
                note = f"Распознано «{recognized}». Возможно, имелось в виду «{suggestion}»."
                j_status = "Уточнение голоса"
            elif status == "DISAGREEMENT":
                note = f"Модели распознавания разошлись: «{recognized}» и «{suggestion}»."
                j_status = "Расхождение моделей"
            else:
                note = "Голосовая фраза не распознана как готовая команда."
                if suggestion:
                    note += f" Вариант: «{suggestion}»."
                j_status = "Черновик голоса"
            self.state.last_result_text = note
            self.state.add_journal(recognized or "Голос", j_status, "warn", note, source="voice")
            self.poll_voice(force=True)
            return

        if "review" in r:
            uid = r["review"]
            current = self.desktop.client.voice.inspect_review(uid)
            if not current:
                self.state.last_result_text = "Голосовой запрос устарел. Повторите команду."
                self.poll_voice(force=True)
                return
            text, question = current
            display_text = str(r.get("text") or text)
            self.state.last_user_text = display_text
            self.state.voice_suggestion = None
            if question:
                res = self.desktop.client.invoke("review_answer", uid, text)
                self.desktop._command_window_suppress_duck = False
                if self.desktop.is_command_window_open():
                    self.desktop.pause_command_window()
                outcome = self.commands.interpret_raw(res, fallback_command=display_text)
                if self._queue_state == "paused_clarify":
                    step_txt = self._current_queue_step_text() or display_text
                    self._handle_queue_step_outcome(step_txt, outcome)
                    return
                self._consume_outcome(display_text, outcome, independent=False, source="voice")
                return
            if self.desktop.host.dictating():
                from skynet.language import FIELD_ACTIONS, dictated

                intent = dictated(text)
                if intent.skill in ("APPEND_DRAFT", "PRESS_ENTER", "PRESS_TAB", "PRESS_BACKSPACE"):
                    if (
                        getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
                        and getattr(self.desktop.port, "field", None) is None
                        and getattr(self.desktop.port, "dictation", None) == ("ergonomic_free",)
                    ):
                        if intent.skill in ("PRESS_ENTER", "PRESS_TAB", "PRESS_BACKSPACE"):
                            rb = self.desktop.client.invoke("rollback_stream_field", "")
                            sp_ticks = (
                                self.desktop.speech.consume_live_dictation_ticks()
                                if hasattr(self.desktop.speech, "consume_live_dictation_ticks")
                                else 0
                            )
                            ticks_tot = max(self._live_dictation_stream_ticks, int(sp_ticks))
                            rb_erased = int(rb.get("erased", 0)) if isinstance(rb, dict) else 0
                            if ticks_tot > 0 or rb_erased > 0:
                                skynet_voice.trace_log(
                                    "[ДИКТОВКА · ПОТОК]",
                                    f"откат перед {intent.skill} · тиков={ticks_tot} · стёрто={rb_erased}",
                                )
                            self._live_dictation_stream_ticks = 0
                            self._live_dictation_stream_ticket = ""
                        field_val = intent.value if intent.skill == "APPEND_DRAFT" else ""
                        if intent.skill == "PRESS_ENTER" and hasattr(self.desktop.port, "set_pending_enter_mode"):
                            from skynet.nlu.stt_local_v2 import classify_dictation_enter_mode_v2

                            self.desktop.port.set_pending_enter_mode(
                                classify_dictation_enter_mode_v2(
                                    raw_spoken or display_text,
                                    had_wake_prefix=had_prefix,
                                )
                            )
                        elif intent.skill == "PRESS_BACKSPACE" and hasattr(self.desktop.port, "set_pending_erase_mode"):
                            from skynet.nlu.stt_local_v2 import classify_dictation_erase_mode_v2

                            self.desktop.port.set_pending_erase_mode(
                                classify_dictation_erase_mode_v2(raw_spoken or display_text)
                            )
                        t_fin0 = time.perf_counter()
                        res = self.desktop.client.invoke("review_field", uid, intent.skill, field_val)
                        fin_ms = (time.perf_counter() - t_fin0) * 1000.0
                        if intent.skill == "APPEND_DRAFT":
                            sp_ticks = (
                                self.desktop.speech.consume_live_dictation_ticks()
                                if hasattr(self.desktop.speech, "consume_live_dictation_ticks")
                                else 0
                            )
                            ticks_tot = max(self._live_dictation_stream_ticks, int(sp_ticks))
                            fin_info = getattr(self.desktop.port, "_last_live_dictation_finish", None)
                            if ticks_tot > 0 or (isinstance(fin_info, dict) and fin_info.get("had_preview")):
                                er_n = int(fin_info.get("erased", 0)) if isinstance(fin_info, dict) else 0
                                ty_n = int(fin_info.get("typed", 0)) if isinstance(fin_info, dict) else 0
                                skynet_voice.trace_log(
                                    "[ДИКТОВКА · ПОТОК]",
                                    f"тиков={ticks_tot} · финал={fin_ms:.1f} мс · стёрто={er_n} · допечатано={ty_n} · «{field_val[:80]}»",
                                )
                            self._live_dictation_stream_ticks = 0
                            self._live_dictation_stream_ticket = ""
                        self.desktop._command_window_suppress_duck = False
                        outcome = self.commands.interpret_raw(res, fallback_command=display_text)
                        self._consume_outcome(display_text, outcome, independent=False, source="voice")
                        return
                    action_label = str(FIELD_ACTIONS[intent.skill])
                    draft_text = intent.value if intent.skill == "APPEND_DRAFT" else text
                    preview_item = self.desktop.client.voice.preview
                    until = (
                        int(preview_item[1].expires)
                        if (preview_item and preview_item[0] == uid)
                        else int(self.desktop.host.clock() + 12)
                    )
                    self.state.quick_actions = []
                    self.state.pending_dictation = PendingDictation(
                        uid=uid,
                        raw_text=text,
                        skill=intent.skill,
                        action_label=action_label,
                        draft_text=draft_text,
                        until=until,
                    )
                    self.state.last_result_text = (
                        f"Диктовка: проверьте действие «{action_label}» и нажмите «Вставить» или «Отмена»."
                    )
                    self.poll_voice(force=True)
                    return
                if intent.skill == "DICTATION_MODE_OFF":
                    if hasattr(self.desktop.speech, "close_dictation_session"):
                        self.desktop.speech.close_dictation_session()
                    t_rb0 = time.perf_counter()
                    rb = self.desktop.client.invoke("rollback_stream_field", "")
                    rb_ms = (time.perf_counter() - t_rb0) * 1000.0
                    sp_ticks = (
                        self.desktop.speech.consume_live_dictation_ticks()
                        if hasattr(self.desktop.speech, "consume_live_dictation_ticks")
                        else 0
                    )
                    ticks_tot = max(self._live_dictation_stream_ticks, int(sp_ticks))
                    rb_erased = int(rb.get("erased", 0)) if isinstance(rb, dict) else 0
                    if ticks_tot > 0 or rb_erased > 0:
                        skynet_voice.trace_log(
                            "[ДИКТОВКА · ПОТОК]",
                            f"откат перед DICTATION_MODE_OFF · тиков={ticks_tot} · финал={rb_ms:.1f} мс · стёрто={rb_erased}",
                        )
                    self._live_dictation_stream_ticks = 0
                    self._live_dictation_stream_ticket = ""
            was_dictating_before_review = (not self.desktop.host.closed) and bool(self.desktop.host.dictating())
            if spk_role == "guest" and not was_dictating_before_review and self._is_text_guest_restricted(text):
                if hasattr(self.desktop.client.voice, "discard_preview"):
                    self.desktop.client.voice.discard_preview(uid)
                self._reply_guest_blocked(display_text, spk_name, source="voice")
                return
            self._trace_nlu_single(text, source="voice")
            self._maybe_enable_session_recycle(text)
            if voice_perf is not None:
                voice_perf.mark_exec_start(command=display_text)
                self._active_turn_perf = voice_perf
            res = self.desktop.client.invoke("review", uid)
            self.desktop._command_window_suppress_duck = False
            if self.desktop.is_command_window_open():
                self.desktop.pause_command_window()
            outcome = self.commands.interpret_raw(res, fallback_command=display_text)
            self._consume_outcome(display_text, outcome, independent=True, source="voice")
            if (
                was_dictating_before_review
                and not self.desktop.host.closed
                and not self.desktop.host.dictating()
                and hasattr(self.desktop, "_sync_audio_ducking")
            ):
                self.desktop._sync_audio_ducking()
            return

        if status == "DECISION_IGNORED":
            self.state.last_result_text = "Для подтверждения скажите «подтверждаю» или «отмена»."
            self.poll_voice(force=True)
            return
        if raw_result is None:
            if hasattr(self.desktop.speech, "close_dictation_session"):
                self.desktop.speech.close_dictation_session()
            if not self.desktop.host.closed and self.desktop.host.dictating():
                self.desktop.client.invoke("rollback_stream_field", "")
                self._live_dictation_stream_ticks = 0
                self._live_dictation_stream_ticket = ""
            self.desktop.stop_audio()
            err_msg = "Ошибка устройства или модели распознавания речи."
            self.state.last_result_text = err_msg
            self.state.add_journal("Дежурство", "Ошибка микрофона", "err", err_msg, source="voice")
            self._apply_all()
            self.poll_voice(force=True)
            return
        if not self.desktop.host.closed and self.desktop.host.dictating():
            self.desktop.client.invoke("rollback_stream_field", "")
            self._live_dictation_stream_ticks = 0
            self._live_dictation_stream_ticket = ""
        if (
            status == "IGNORED"
            and not self.desktop.host.closed
            and getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
            and not self.desktop.host.dictating()
            and not self.state.has_active_decision()
            and not self.state.has_active_clarification()
            and not self.desktop.host.pending
        ):
            unrec_body = ""
            from_cw_unprefixed = False
            if had_prefix:
                src_spoken = raw_spoken or str(r.get("text") or "")
                unrec_body = str(skynet_voice.address(src_spoken, ergonomic=True) or src_spoken).strip()
            elif cw_active:
                unrec_body = str(r.get("text") or raw_spoken or "").strip()
                from_cw_unprefixed = True
            elif not from_command_window and not self.desktop.standby:
                unrec_body = str(r.get("text") or raw_spoken or "").strip()
            body_norm = " ".join(
                unrec_body.lower().replace("ё", "е").strip(" .,!?;:—–-«»\"'").split()
            )
            is_negation = is_standalone_voice_negation_v2(body_norm)
            is_confirm_token = body_norm in {"да", "нет", "отмена", "подтверждаю", "ок"}
            if len(body_norm) >= 2 and not is_negation and not is_confirm_token:
                llm_mode = str(self.desktop.options.get("llm_mode") or "auto_hybrid").strip().lower()
                cog = getattr(self, "cognitive_core", None)
                cog_allowed = (not self.desktop.smoke) or bool(getattr(self, "_allow_cognitive_in_smoke", False))
                cog_ready = bool(
                    cog_allowed
                    and llm_mode != "off"
                    and cog is not None
                    and cog.is_available()
                )
                from skynet.nlu.cognitive_memory_v2 import (
                    is_open_memory_screen_command_v2,
                    is_open_seed_lab_screen_command_v2,
                )
                from skynet.nlu.self_diag_v2 import (
                    collect_flight_recorder_context_v2,
                    format_offline_self_diagnosis_ru,
                    is_self_diagnosis_query_v2,
                )

                v_emb = r.get("speaker_emb") or (voice_perf.speaker_emb if voice_perf is not None else None)
                v_dur = float(
                    r.get("speaker_duration_s")
                    or (
                        raw_result.duration
                        if isinstance(raw_result, skynet_voice.Endpoint)
                        else (voice_perf.utterance_duration_s if voice_perf is not None and voice_perf.utterance_duration_s > 0 else 1.5)
                    )
                )
                if len(body_norm) >= 8 and self._try_handle_speaker_filter_toggle(
                    unrec_body,
                    source="voice",
                    speaker_role=spk_role,
                    speaker_name=spk_name,
                    voice_emb=v_emb,
                    duration_s=v_dur,
                ):
                    self._apply_all()
                    self.poll_voice(force=True)
                    return

                if len(body_norm) >= 6 and is_open_seed_lab_screen_command_v2(unrec_body):
                    self._run_open_seed_lab_screen_command(unrec_body, source="voice", speak=True)
                    return

                if len(body_norm) >= 6 and is_open_memory_screen_command_v2(unrec_body):
                    self._run_open_memory_screen_command(unrec_body, source="voice", speak=True)
                    return

                if len(body_norm) >= 4 and self._try_handle_memory_command(
                    unrec_body,
                    source="voice",
                    speaker_role=spk_role,
                    speaker_name=spk_name,
                ):
                    self._apply_all()
                    self.poll_voice(force=True)
                    return

                if len(body_norm) >= 4 and is_self_diagnosis_query_v2(unrec_body):
                    prof_p = None if self.desktop.host.closed else self.desktop.host.profile.path
                    diag_ctx = collect_flight_recorder_context_v2(
                        prof_p,
                        live_hw_snapshot=self._build_live_hw_diag_snapshot(),
                    )
                    if cog_ready:
                        self.start_cognitive_voice_turn(
                            unrec_body,
                            source="voice",
                            diag_context=str(diag_ctx.get("sanitized_prompt_context") or ""),
                            speaker_name=spk_name,
                            speaker_role=spk_role,
                        )
                        return
                    if not from_cw_unprefixed or cog_allowed:
                        diag_reply = format_offline_self_diagnosis_ru(diag_ctx, voice_concise=True)
                        self.state.quick_actions = []
                        self.state.voice_suggestion = None
                        self.state.teachable_phrase = None
                        self.state.last_user_text = unrec_body
                        self.state.last_result_text = diag_reply
                        self.state.add_journal(unrec_body, "Самодиагностика", "ok", diag_reply, source="voice")
                        if self.desktop.get_spoken_mode() != "off":
                            if self.desktop.is_command_window_open():
                                self.desktop.pause_command_window()
                            self.desktop.speak_reply(diag_reply)
                        self._apply_all()
                        self.poll_voice(force=True)
                        return

                if len(body_norm) >= 4 and cog_ready:
                    self.start_cognitive_voice_turn(
                        unrec_body,
                        source="voice",
                        speaker_name=spk_name,
                        speaker_role=spk_role,
                    )
                    return

                if not from_cw_unprefixed:
                    reply_phrase = self._pick_unrecognized_command_reply()
                    self.state.quick_actions = []
                    self.state.voice_suggestion = None
                    self.state.last_user_text = unrec_body
                    self.state.last_result_text = reply_phrase
                    self.state.teachable_phrase = self._is_phrase_teachable(unrec_body)
                    self.state.add_journal(unrec_body, "Не распознано", "warn", reply_phrase, source="voice")
                    will_speak_unrec = self.desktop.get_spoken_mode() != "off"
                    if will_speak_unrec:
                        if self.desktop.is_command_window_open():
                            self.desktop.pause_command_window()
                        self.desktop.speak_reply(reply_phrase)
                    elif cw_active and self.desktop.is_command_window_open():
                        self.desktop._advance_command_window_clock()
                        if self.desktop._command_window_remaining <= 0.25:
                            self.desktop.close_command_window(reset_duck=True)
                    self._apply_all()
                    self.poll_voice(force=True)
                    return
        if not self.desktop.standby:
            self.state.last_result_text = (
                "Нет подтверждённой команды. Повторите фразу целиком и сделайте паузу в конце."
            )
            self.poll_voice(force=True)
        elif cw_active:
            if self.desktop.is_command_window_open():
                self.desktop._advance_command_window_clock()
                if self.desktop._command_window_remaining <= 0.25:
                    self.desktop.close_command_window(reset_duck=True)
            self.poll_voice(force=True)

    def apply_dictation(self, uid: str, skill: str, text: str) -> None:
        cur = self.state.pending_dictation
        if cur is None or cur.uid != uid:
            return
        value = text if skill == "APPEND_DRAFT" else ""
        self.state.pending_dictation = None
        res = self.desktop.client.invoke("review_field", uid, skill, value)
        outcome = self.commands.interpret_raw(res, fallback_command=cur.raw_text)
        self._consume_outcome(cur.raw_text, outcome, independent=False, source="voice")

    def cancel_dictation(self, uid: str) -> None:
        if not self.desktop.host.closed and self.desktop.host.dictating():
            self.desktop.client.invoke("rollback_stream_field", "")
            self._live_dictation_stream_ticks = 0
            self._live_dictation_stream_ticket = ""
        cur = self.state.pending_dictation
        if cur is None or (uid and cur.uid != uid):
            if (
                not self.desktop.host.closed
                and not self.desktop.host.dictating()
                and hasattr(self.desktop, "_sync_audio_ducking")
            ):
                self.desktop._sync_audio_ducking()
            return
        self.state.pending_dictation = None
        if hasattr(self.desktop.client.voice, "discard_preview"):
            self.desktop.client.voice.discard_preview(cur.uid)
        self.state.last_result_text = "Вставка диктовки отменена."
        self.state.add_journal(
            cur.raw_text, "Диктовка отменена", "warn", self.state.last_result_text, source="voice"
        )
        if (
            not self.desktop.host.closed
            and not self.desktop.host.dictating()
            and hasattr(self.desktop, "_sync_audio_ducking")
        ):
            self.desktop._sync_audio_ducking()
        self.poll_voice(force=True)

    def trigger_push_to_talk(self) -> None:
        self.cancel_cognitive_voice_turn()
        d = self.desktop
        if (
            not d.host.closed
            and d.host.dictating()
            and d.worker is not None
            and d.stop_event is not None
            and getattr(d.stop_event, "kind", "") == "listen"
        ):
            if hasattr(d.speech, "close_dictation_session"):
                d.speech.close_dictation_session()
            if hasattr(d.speech, "clear_live_dictation_partial"):
                d.speech.clear_live_dictation_partial()
            d.client.invoke("rollback_stream_field", "")
            self._live_dictation_stream_ticks = 0
            self._live_dictation_stream_ticket = ""
        else:
            self._maybe_prewarm_tts_smart(reason="push_to_talk")
        super().trigger_push_to_talk()

    def _after_page_mutation(self) -> None:
        if self.state.pending_decision is not None and not self.desktop.host.pending:
            self.state.pending_decision.resolved = True
            self.state.pending_decision = None
            self.state.blocked_second_request = None
        if (
            self.state.pending_clarification is not None
            and self.state.pending_clarification.code not in (
                "reminders_speak",
                "voice_update_confirm",
                "scenario_close_confirm",
            )
            and not self.desktop.host.pending
        ):
            self.state.pending_clarification = None
            self.state.blocked_second_request = None
        self._refresh_clarification_hint()
        self._sync_stage_live_data()
        self.poll_voice(force=True)
        self.desktop.refresh_facts()

    def _open_import_wizard_from_diagnostics(self) -> None:
        self.open_expanded("settings")
        sp = self.settings_page
        sp._expand_import_wizard()
        sc = getattr(sp, "scroll", None)
        c4 = getattr(sp, "_c4_card", None)
        if sc is not None and c4 is not None:
            sc.ensureWidgetVisible(c4, 0, 24)

    def _on_compact_mode_saved(self, mode_code: str) -> None:
        self.set_behavior(BehaviorMode.AUTO_EXPAND if mode_code == "A" else BehaviorMode.SILENT)

    def _on_page_selected(self, key: str) -> None:
        if key != "settings" and hasattr(self, "settings_page") and hasattr(self.settings_page, "revert_orb_style_preview"):
            self.settings_page.revert_orb_style_preview()
        if key == "commands":
            if self._sync_stage_live_data():
                self.expanded.apply_stage_live_data(self.state)
        elif key == "reminders":
            self.state.unread_count = self.reminders_page.refresh(force=True)
        elif key == "chat":
            self.chat_page.ensure_open()
            self.chat_page._sync_contour_badge()
        elif key == "learning":
            self.learning_page.refresh()
        elif key == "capture":
            self.windows_page.program_note.setText(self.desktop.program_note.text())
            ref_m = getattr(self.windows_page, "refresh_monitors", None)
            if callable(ref_m):
                ref_m(preserve_selection=True)
            ref = getattr(self.windows_page, "refresh_recordings", None)
            if callable(ref):
                ref()
        elif key == "tunnels":
            self.tunnels_page.refresh(auto_import=True)
        elif key == "settings":
            self.settings_page.pack_view.refresh()
            self.settings_page.refresh_import_sources()
        elif key == "diagnostics":
            self.diagnostics_page.update_from_state(self.state)
            self.diagnostics_page.refresh()

    def refresh_lab_context(self) -> None:
        self.diagnostics_page.update_panel.refresh_context()
        self.settings_page.refresh_import_sources()

    def _on_mic_level_fast_update(self) -> None:
        if hasattr(self, "diagnostics_page"):
            vs = self.state.voice_state
            active_mic = vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT)
            self.diagnostics_page.mic_meter.set_reading(
                self.state.mic_level,
                self.state.mic_db,
                active=active_mic,
            )

    def notify_voice_draft(self, text: str, suggestion: str | None = None) -> None:
        """Synchronize voice DRAFT outcome from Desktop into Modern UI with teachable phrase check."""
        clean = str(text or "").strip()
        if not clean:
            return
        self.state.quick_actions = []
        self.state.last_user_text = clean
        note = "Голосовая фраза не распознана как готовая команда."
        if suggestion:
            note += f" Вариант: «{suggestion}»."
        self.state.last_result_text = note
        self.state.add_journal(clean, "Черновик голоса", "warn", note, source="voice")
        tp = self._is_phrase_teachable(clean)
        self.state.teachable_phrase = tp
        self.state.voice_suggestion = VoiceSuggestion(
            kind="DRAFT",
            recognized=clean,
            suggestion=str(suggestion or "").strip(),
            can_teach=(tp is not None),
        )
        self._apply_all()

    def on_teach_phrase_requested(self) -> None:
        item = self.state.teachable_phrase
        if item is None:
            return
        text, snap_ctx, snap_epoch = item
        d = self.desktop
        h = d.host
        standby_address_only = bool(
            d.worker is not None
            and d.stop_event is not None
            and getattr(d.stop_event, "kind", None) == "address"
        )
        if (
            h.closed
            or h.context != snap_ctx
            or h.epoch != snap_epoch
            or h.pending
            or h.dictating()
            or (d.worker and not d.client.voice.output and not standby_address_only)
        ):
            self.state.teachable_phrase = None
            self.state.voice_suggestion = None
            d.show_correction()
            self.state.last_result_text = (
                "Контекст или состояние сеанса изменились. Фраза не перенесена в обучение."
            )
            self._apply_all()
            return
        if self.learning_page.phrase_input.text().strip() != "":
            self.state.teachable_phrase = None
            self.state.voice_suggestion = None
            d.show_correction()
            self.open_expanded("learning")
            self.learning_page.note_label.setText(
                "Завершите или очистите текущий черновик фразы."
            )
            return
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        d.show_correction()
        was_standby = bool(d.standby)
        if standby_address_only and hasattr(d, "pause_standby_address"):
            d.pause_standby_address()
            d.offer()
        elif was_standby and d.worker and d.client.voice.output:
            d.interrupt_reply()
            d.offer()
        else:
            d.cancel()
        self.open_expanded("learning")
        self.learning_page.fill_lesson(text)
        self.learning_page.phrase_input.setFocus()
        if was_standby and d.standby and not d.exiting and not h.closed:
            d.resume_audio()

    def _sync_real_recording(self) -> bool:
        """Reflect real recorder state from Desktop/Windows port without any fake lab timer."""
        d = self.desktop
        rec = d.port.recorder
        active = bool(rec.proc or d.starting_capture() or d.port.finalizing or rec.closing)
        elapsed = int(time.monotonic() - rec.started) if (rec.proc and rec.started) else 0
        changed = (active != self.state.recording_active) or (active and elapsed != self.state.recording_seconds)
        self.state.recording_active = active
        self.state.recording_allowed = bool(d.options.get("capture", False))
        self.state.recording_seconds = elapsed
        return changed

    def _evict_peers_before_llm_wake(self) -> None:
        """On Tier <= 2 GPUs (< 9 GiB VRAM), softly park idle STT/TTS before cold LLM GPU wake."""
        speech = getattr(self.desktop, "speech", None)
        if speech is None:
            return
        try:
            if hasattr(speech, "park_local_stt"):
                speech.park_local_stt()
            if hasattr(speech, "park_local_neural"):
                speech.park_local_neural()
        except Exception:
            pass

    def _build_live_hw_diag_snapshot(self) -> dict:
        tel = getattr(self.state, "telemetry", None)
        cog = getattr(self, "cognitive_core", None)
        cog_tel = cog.telemetry() if cog is not None else {}
        llm_mode = str(self.desktop.options.get("llm_mode") or "auto_hybrid")
        llm_status = (
            f"{cog_tel.get('model_name') or llm_mode} ({cog_tel.get('state') or 'parked'}, "
            f"{float(cog_tel.get('vram_mib') or 0.0):.0f} МБ VRAM)"
        )
        if tel is None:
            return {"hardware_tier": int(getattr(self, "_hardware_tier", 3)), "llm_status": llm_status}
        return {
            "hardware_tier": int(getattr(tel, "hardware_tier", getattr(self, "_hardware_tier", 3))),
            "pc_cpu_name": str(getattr(tel, "pc_cpu_name", "") or ""),
            "pc_cpu_percent": float(getattr(tel, "pc_cpu_percent", 0.0) or 0.0),
            "pc_ram_used_gb": float(getattr(tel, "pc_ram_used_gb", 0.0) or 0.0),
            "pc_ram_total_gb": float(getattr(tel, "pc_ram_total_gb", 0.0) or 0.0),
            "gpu_name": str(getattr(tel, "gpu_name", "") or ""),
            "gpu_vram_used_mb": float(getattr(tel, "gpu_vram_used_mb", 0.0) or 0.0),
            "gpu_vram_total_mb": float(getattr(tel, "gpu_vram_total_mb", 0.0) or 0.0),
            "vram_total_mb": float(getattr(tel, "vram_total_mb", 0.0) or 0.0),
            "gpu_mode": str(getattr(tel, "gpu_mode", "parked") or "parked"),
            "stack_label": str(getattr(tel, "stack_label", "") or ""),
            "llm_status": llm_status,
        }

    def cancel_cognitive_voice_turn(self) -> None:
        """Immediately abort active voice LLM generation and drain/close streaming TTS queue (0 trailing speech)."""
        ev = self._cognitive_cancel_event
        if ev is not None:
            ev.set()
        sq = self._cognitive_sentence_q
        if sq is not None:
            try:
                while True:
                    sq.get_nowait()
            except Exception:
                pass
            try:
                sq.put_nowait(None)
            except Exception:
                pass
        cog = getattr(self, "cognitive_core", None)
        if cog is not None and self._cognitive_active:
            try:
                cog.cancel_active()
            except Exception:
                pass
        self._cognitive_active = False
        self._cognitive_audio_inflight_run_id = 0
        self._dialogue_followup_pending_after_speak = False

    def _build_voice_tts_options(self) -> dict:
        self._sync_voice_register_runtime_hints()
        d = self.desktop
        opts = dict(d.options)
        if opts.get("voice") == "ruslan":
            opts["voice"] = "edge"
        opts["interrupt"] = bool(d.standby and opts.get("interrupt", True))
        opts["ergonomic_chain"] = True
        opts["live_audio_heal"] = bool(not d.smoke and QApplication.platformName().lower() != "offscreen")
        if opts.get("voice") == "edge" and not d.host.closed:
            from skynet.profile import tts_cache_dir

            opts["online_once"] = True
            opts["edge_direct"] = True
            opts["tts_cache_dir"] = tts_cache_dir(d.host.profile.path)
        return opts

    def _is_text_guest_restricted(self, command_text: str) -> bool:
        from skynet.language import interpret_request
        from skynet.nlu.app_atlas import parse_ergonomic_app_command
        from skynet.nlu.morphology import canonicalize_ergonomic_command
        from skynet.nlu.speaker_id_v2 import is_guest_restricted_skill_v2

        clean = str(command_text or "").strip()
        if not clean or self.desktop.host.closed:
            return False
        now_ts = self.desktop.host.ready()
        intent = interpret_request(clean, now_ts)
        if is_guest_restricted_skill_v2(intent.skill):
            return True
        if intent.skill == "DENY":
            dyn = parse_ergonomic_app_command(clean)
            if dyn is not None and is_guest_restricted_skill_v2(dyn.skill):
                return True
            canon = canonicalize_ergonomic_command(clean, now=now_ts)
            if canon.kind == "shell" and canon.shell_kind in ("update_check", "devtunnel"):
                return True
            if canon.kind == "intent" and is_guest_restricted_skill_v2(canon.skill):
                return True
            ev = self.desktop.host.personal(clean)
            if getattr(ev, "state", "") == "unique":
                meaning = str(getattr(ev, "meaning", "") or "")
                if is_guest_restricted_skill_v2(meaning):
                    return True
        return False

    def _reply_guest_blocked(self, command_text: str, speaker_name: str, *, source: str = "voice") -> None:
        from skynet import voice as skynet_voice
        from skynet.nlu.speaker_id_v2 import format_guest_restriction_reply_ru

        reply_txt = format_guest_restriction_reply_ru(speaker_name)
        self.state.quick_actions = []
        self.state.voice_suggestion = None
        self.state.teachable_phrase = None
        self.state.last_user_text = str(command_text or "").strip()
        self.state.last_result_text = reply_txt
        self.state.add_journal(
            self.state.last_user_text or "Голос",
            "Домашний профиль · ограничено",
            "warn",
            reply_txt,
            source=source,
        )
        skynet_voice.trace_log(
            "[ГОЛОС · ДОМАШНИЙ КОНТУР]",
            f"профиль «{speaker_name or 'Гость'}» -> заблокировано «{self.state.last_user_text[:100]}»",
        )
        if self.desktop.get_spoken_mode() != "off":
            if self.desktop.is_command_window_open():
                self.desktop.pause_command_window()
            self._sync_voice_register_runtime_hints()
            self.desktop.speak_reply(reply_txt)
        self._apply_all()
        self.poll_voice(force=True)

    def _evaluate_voice_speaker_gate(
        self,
        r: dict,
        *,
        raw_spoken: str,
        voice_perf,
        raw_result,
        cw_active: bool,
    ) -> tuple[bool, str, str]:
        """Verify voice timbre against `SpeakerPassportStoreV2` enforcing Rules 1..3."""
        from skynet import voice as skynet_voice
        from skynet.language import parse as _parse_s1
        from skynet.nlu.speaker_id_v2 import (
            EXPERIMENTAL_SPEAKER_ID_LOCKED,
            STAGE_STRANGER_HINT_RU,
            SpeakerPassportStoreV2,
            is_unconditional_stop_or_cancel_v2,
        )

        if self.desktop.host.closed or getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic":
            return (True, "owner", "")

        status = str(r.get("status") or "")
        spoken_candidate = str(r.get("text") or raw_spoken or "").strip()
        has_ask = bool(
            self.state.has_active_decision()
            or (
                self.state.pending_clarification is not None
                and self.state.pending_clarification.code in ("voice_update_confirm", "scenario_close_confirm")
            )
        )
        dec_voice = str(r.get("decision_voice") or "")
        if not dec_voice and self.state.has_active_decision() and spoken_candidate:
            dec_skill = str(r.get("decision_skill") or getattr(self.state.pending_decision, "skill", "") or "")
            norm_fn = getattr(skynet_voice, "normalize_voice_decision", None)
            if callable(norm_fn):
                dec_voice = str(norm_fn(spoken_candidate, skill=dec_skill) or "")

        # Rule 1: Unconditional priority for Stop / Silence / ASK Reject
        is_stop_intent = False
        if spoken_candidate:
            stripped_stop = str(skynet_voice.address(spoken_candidate, ergonomic=True) or spoken_candidate).strip()
            is_stop_intent = _parse_s1(stripped_stop).skill in ("STOP_TALKING", "STOP_LISTEN")
        if (
            dec_voice == "reject"
            or is_stop_intent
            or is_unconditional_stop_or_cancel_v2(spoken_candidate, has_active_ask=has_ask)
        ):
            if self._cognitive_active and is_unconditional_stop_or_cancel_v2(
                spoken_candidate, has_active_ask=False
            ):
                self.cancel_cognitive_voice_turn()
            return (True, "owner", "")

        # 0.9.42 Hard lock: unconditionally pass 100% of voice commands as ("owner", "") without touching speaker_passport.json
        if EXPERIMENTAL_SPEAKER_ID_LOCKED:
            self._cw_verified_speaker = None
            return (True, "owner", "")

        store = SpeakerPassportStoreV2(self.desktop.host.profile.path)
        if not store.enabled or not store.has_active_owner():
            self._cw_verified_speaker = None
            return (True, "owner", "")

        emb = r.get("speaker_emb")
        if emb is None and voice_perf is not None:
            emb = getattr(voice_perf, "speaker_emb", None)
        if isinstance(r.get("speaker_duration_s"), (int, float)):
            dur_s = float(r["speaker_duration_s"])
        elif isinstance(raw_result, skynet_voice.Endpoint) and raw_result.duration > 0:
            dur_s = float(raw_result.duration)
        elif voice_perf is not None and getattr(voice_perf, "utterance_duration_s", 0.0) > 0:
            dur_s = float(voice_perf.utterance_duration_s)
        else:
            dur_s = 1.5

        now_m = time.monotonic()
        if not cw_active and status != "WAKE":
            self._cw_verified_speaker = None

        cached = self._cw_verified_speaker
        cached_valid = bool(cw_active and cached is not None and now_m < cached[1])

        if cached_valid and dur_s < 0.75:
            cw_prof = cached[0]
            if emb is None:
                return (True, str(getattr(cw_prof, "role", "owner")), str(getattr(cw_prof, "name", "")))
            dec_short = store.verify(emb, duration_s=dur_s, is_short_utterance=True)
            if dec_short.allowed and dec_short.matched_profile is not None:
                ttl = max(10.0, float(self.desktop.command_window_seconds()) + 2.0)
                self._cw_verified_speaker = (dec_short.matched_profile, now_m + ttl)
                return (True, dec_short.speaker_role, dec_short.speaker_name)
            if dec_short.best_score >= max(0.25, dec_short.threshold - 0.14):
                return (True, str(getattr(cw_prof, "role", "owner")), str(getattr(cw_prof, "name", "")))
            dec = dec_short
        else:
            dec = store.verify(
                emb,
                duration_s=dur_s,
                is_short_utterance=(status == "WAKE" or dur_s < 0.80),
            )

        if dec.allowed and dec.matched_profile is not None:
            if status == "WAKE" or cw_active:
                ttl = max(10.0, float(self.desktop.command_window_seconds()) + 2.0)
                self._cw_verified_speaker = (dec.matched_profile, now_m + ttl)
            return (True, dec.speaker_role, dec.speaker_name)

        # Rule 2: Alien timbre -> silent ignore (0 TTS speech!) + trace log + gentle Stage hint
        if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
            self.desktop.client.voice.discard_preview(r["review"])
        if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
            self.desktop.client.voice.take_correction(r["edit"])
        pct = int(round(dec.best_score * 100.0))
        thr_pct = int(round(dec.threshold * 100.0))
        skynet_voice.trace_log(
            "[ГОЛОС · ЧУЖОЙ ТЕМБР]",
            f"отклонено (лучшее сходство {pct}% < порога {thr_pct}%)"
            + (f" · «{spoken_candidate[:100]}»" if spoken_candidate else ""),
        )
        self.state.voice_suggestion = None
        self.state.teachable_phrase = None
        self.state.last_result_text = STAGE_STRANGER_HINT_RU
        self._apply_all()
        self.poll_voice(force=True)
        return (False, "", "")

    def _try_handle_speaker_filter_toggle(
        self,
        text: str,
        *,
        source: str = "text",
        speaker_role: str = "owner",
        speaker_name: str = "",
        voice_emb=None,
        duration_s: float = 1.5,
    ) -> bool:
        """Rule 4: Toggle Speaker ID from PC keyboard (`source=='text'`) or verified `'owner'` voice ONLY."""
        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return False
        from skynet import voice as skynet_voice
        from skynet.nlu.speaker_id_v2 import (
            EXPERIMENTAL_SPEAKER_ID_LOCKED,
            SPEAKER_ID_LOCKED_REPLY_RU,
            STAGE_STRANGER_HINT_RU,
            SpeakerPassportStoreV2,
            parse_speaker_filter_toggle_command_v2,
            verify_speaker_embedding,
        )

        target_en = parse_speaker_filter_toggle_command_v2(text)
        if target_en is None:
            return False

        if EXPERIMENTAL_SPEAKER_ID_LOCKED:
            reply_txt = SPEAKER_ID_LOCKED_REPLY_RU
            self.state.quick_actions = []
            self.state.voice_suggestion = None
            self.state.teachable_phrase = None
            self.state.last_user_text = text
            self.state.last_result_text = reply_txt
            self.state.add_journal(text, "Speaker ID", "info", reply_txt, source=source)
            skynet_voice.trace_log("[ГОЛОС · SPEAKER ID]", f"ЗАБЛОКИРОВАНО ({source}): «{reply_txt}»")
            sp_mode = self.desktop.get_spoken_mode()
            will_speak = (sp_mode == "always") or (sp_mode == "voice_only" and source == "voice")
            if will_speak:
                if self.desktop.is_command_window_open():
                    self.desktop.pause_command_window()
                self._sync_voice_register_runtime_hints()
                self.desktop.speak_reply(reply_txt)
            return True

        store = SpeakerPassportStoreV2(self.desktop.host.profile.path)

        if source == "voice":
            if speaker_role == "guest":
                self._reply_guest_blocked(text, speaker_name, source="voice")
                return True
            if store.has_active_owner():
                # Even if store.enabled is currently False, require verified owner timbre on voice!
                class _ForceOwnerCheck:
                    enabled = True
                    strictness = store.strictness
                    profiles = [p for p in store.profiles if p.role == "owner"]

                v_dec = verify_speaker_embedding(_ForceOwnerCheck(), voice_emb, duration_s=duration_s)
                if not v_dec.allowed or v_dec.matched_profile is None:
                    pct = int(round(v_dec.best_score * 100.0))
                    thr_pct = int(round(v_dec.threshold * 100.0))
                    skynet_voice.trace_log(
                        "[ГОЛОС · ЧУЖОЙ ТЕМБР]",
                        f"запрещено управление Speaker ID (лучшее сходство {pct}% < порога {thr_pct}%)",
                    )
                    self.state.last_result_text = STAGE_STRANGER_HINT_RU
                    return True
            elif target_en is True:
                msg_no_owner = "Сначала запишите хотя бы один голос владельца в Настройках."
                self.state.last_user_text = text
                self.state.last_result_text = msg_no_owner
                self.state.add_journal(text, "Speaker ID", "warn", msg_no_owner, source="voice")
                return True

        store.set_enabled(target_en)
        sp = getattr(self, "settings_page", None)
        if sp is not None and hasattr(sp, "sync_speaker_passport_ui"):
            sp.sync_speaker_passport_ui()
        if target_en:
            if store.has_active_owner():
                reply_txt = "Проверка голоса включена. Доверенные профили активны."
            else:
                reply_txt = "Проверка голоса включена (запишите голос владельца в Настройках, пока режим прозрачный)."
        else:
            reply_txt = "Проверка голоса отключена. Все сохранённые профили голосов сохранены."
        self.state.quick_actions = []
        self.state.voice_suggestion = None
        self.state.teachable_phrase = None
        self.state.last_user_text = text
        self.state.last_result_text = reply_txt
        self.state.add_journal(text, "Speaker ID", "ok", reply_txt, source=source)
        skynet_voice.trace_log("[ГОЛОС · SPEAKER ID]", f"{'ВКЛ' if target_en else 'ВЫКЛ'} ({source}): «{reply_txt}»")
        sp_mode = self.desktop.get_spoken_mode()
        will_speak = (sp_mode == "always") or (sp_mode == "voice_only" and source == "voice")
        if will_speak:
            if self.desktop.is_command_window_open():
                self.desktop.pause_command_window()
            self._sync_voice_register_runtime_hints()
            self.desktop.speak_reply(reply_txt)
        return True

    def _attach_cognitive_stream_audio(
        self,
        run_id: int,
        sentence_q,
        opts: dict,
        cancel_ev: threading.Event,
        retries_left: int = 30,
    ) -> None:
        """Attach Desktop.audio('speak', speak_stream) once any active mic/audio worker finishes exiting."""
        if self._shut_down or self.desktop.exiting or run_id != self._cognitive_run_id or cancel_ev.is_set():
            if self._cognitive_audio_inflight_run_id == run_id:
                self._cognitive_audio_inflight_run_id = 0
            return
        if self.desktop.worker is not None or self.desktop.stopping():
            if retries_left > 0:
                QTimer.singleShot(
                    20,
                    lambda rid=run_id, q=sentence_q, o=opts, ce=cancel_ev, rl=retries_left - 1: (
                        self._attach_cognitive_stream_audio(rid, q, o, ce, retries_left=rl)
                    ),
                )
            else:
                if self._cognitive_audio_inflight_run_id == run_id:
                    self._cognitive_audio_inflight_run_id = 0
                    self._cognitive_audio_done_run_id = run_id
                if self._dialogue_followup_pending_after_speak and not self._cognitive_active:
                    self._dialogue_followup_pending_after_speak = False
                    if self.can_open_dialogue_followup_window():
                        self.open_dialogue_followup_window(8)
            return
        mon = bool(opts.get("interrupt", False))
        self.desktop.audio(
            "speak",
            lambda c, q=sentence_q, o=opts, ce=cancel_ev: self.desktop.speech.speak_stream(
                q, o, c, on_cancel=ce.set
            ),
            monitor=mon,
        )
        if self.desktop.worker is None and self._cognitive_audio_inflight_run_id == run_id:
            self._cognitive_audio_inflight_run_id = 0
            self._cognitive_audio_done_run_id = run_id
            if self._dialogue_followup_pending_after_speak and not self._cognitive_active:
                self._dialogue_followup_pending_after_speak = False
                if self.can_open_dialogue_followup_window():
                    self.open_dialogue_followup_window(8)

    def _try_handle_memory_command(
        self,
        text: str,
        *,
        source: str = "voice",
        speaker_role: str = "owner",
        speaker_name: str = "",
    ) -> bool:
        """Handle explicit owner long-term memory commands («запомни…», «что ты помнишь», «забудь…»)."""
        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return False
        if getattr(self.desktop.host, "policy", "strict_lab") == "strict_lab":
            return False
        from skynet import voice as skynet_voice
        from skynet.nlu.cognitive_memory_v2 import (
            CognitiveMemoryStoreV2,
            format_memory_list_reply_ru,
            parse_memory_command_v2,
        )

        cmd = parse_memory_command_v2(text)
        if cmd is None:
            return False
        if source == "voice" and speaker_role == "guest" and cmd.action in ("remember", "forget"):
            self._reply_guest_blocked(text, speaker_name, source="voice")
            return True
        store = CognitiveMemoryStoreV2(self.desktop.host.profile.path)
        tone = "ok"
        label = "Память Ядра"
        if cmd.action == "remember":
            fact, err = store.add_fact(cmd.payload, source="voice" if source == "voice" else "chat", origin_quote=text)
            if fact is not None:
                reply_txt = f"Запомнила: {fact.fact_text}"
            else:
                reply_txt = err or "Не удалось сохранить факт в памяти."
                tone = "warn"
                label = "Память · отклонено"
        elif cmd.action == "list":
            facts = store.list_facts()
            reply_txt = format_memory_list_reply_ru(facts, concise_voice=(source == "voice"))
        else:
            if not cmd.payload:
                reply_txt = "Уточните, какой именно факт нужно забыть, или удалите его в разделе «Память»."
                tone = "warn"
            else:
                removed = store.forget_matching(cmd.payload)
                if removed is not None:
                    reply_txt = f"Забыла факт: {removed.fact_text}."
                    lp = getattr(self, "learning_page", None)
                    if lp is not None and hasattr(lp, "show_memory_undo_banner"):
                        lp.show_memory_undo_banner(removed)
                else:
                    reply_txt = "Не нашла подходящего факта в памяти."
                    tone = "warn"

        self.state.quick_actions = []
        self.state.voice_suggestion = None
        self.state.teachable_phrase = None
        self.state.last_user_text = text
        self.state.last_result_text = reply_txt
        self.state.add_journal(text, label, tone, reply_txt, source=source)
        skynet_voice.trace_log("[ЯДРО v2 · ПАМЯТЬ]", f"{cmd.action} ({source}): «{reply_txt[:140]}»")
        lp = getattr(self, "learning_page", None)
        if lp is not None and hasattr(lp, "refresh_memory_view"):
            try:
                lp.refresh_memory_view()
            except Exception:
                pass
        sp_mode = self.desktop.get_spoken_mode()
        will_speak = (sp_mode == "always") or (sp_mode == "voice_only" and source == "voice")
        if will_speak:
            if self.desktop.is_command_window_open():
                self.desktop.pause_command_window()
            self.desktop.speak_reply(reply_txt)
        return True

    def _current_gaming_load_level(self, *, game_active: bool | None = None) -> str:
        from skynet.nlu.reply_variants_v2 import (
            classify_gaming_load_level_v2,
            detect_gaming_foreground,
            detect_running_game_process_v2,
        )

        if game_active is None:
            if self.desktop.smoke and self._last_gaming_load_level == "none":
                return "none"
            is_game = bool(detect_gaming_foreground() or detect_running_game_process_v2())
        else:
            is_game = bool(game_active)
        if not is_game:
            return "none"
        cog = getattr(self, "cognitive_core", None)
        if cog is not None and hasattr(cog, "gaming_load_level"):
            return cog.gaming_load_level(gaming_active=True)
        tot = float(self._last_gpu_vram_total_mb or 0.0)
        used = float(self._last_gpu_vram_used_mb or 0.0)
        free_v = max(0.0, tot - used) if tot > 0.0 else None
        return classify_gaming_load_level_v2(
            free_vram_mib=free_v,
            gpu_util_pct=self._last_gpu_util_pct,
            hw_tier=int(getattr(self, "_hw_tier", 3)),
            game_active=True,
        )

    def is_dialogue_followup_enabled(self) -> bool:
        return bool(self.desktop.options.get("dialogue_followup_window", True))

    def can_open_dialogue_followup_window(self) -> bool:
        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return False
        if not self.desktop.standby or not self.is_dialogue_followup_enabled():
            return False
        if self.desktop.host.dictating():
            return False
        if (
            self.state.has_active_decision()
            or self.state.has_active_clarification()
            or self.desktop.host.pending is not None
            or bool(self.state.waiting_label)
            or self.state.pending_dictation is not None
        ):
            return False
        if self._current_gaming_load_level() != "none":
            return False
        return True

    def is_dialogue_followup_open(self) -> bool:
        if not self._dialogue_followup_open:
            return False
        if self._shut_down or self.desktop.exiting or self.desktop.host.closed or not self.desktop.standby:
            return False
        if self.desktop.host.dictating() or self._current_gaming_load_level() != "none":
            return False
        return True

    def _advance_dialogue_followup_clock(self) -> None:
        if not self._dialogue_followup_open:
            return
        now = float(self._dialogue_followup_clock())
        if self._dialogue_followup_paused or self._cognitive_active:
            self._dialogue_followup_last_ts = now
            return
        if (
            self.desktop.worker is not None
            and self.desktop.stop_event is not None
            and getattr(self.desktop.stop_event, "kind", "") in ("speak", "preview", "prepare")
        ):
            self._dialogue_followup_last_ts = now
            return
        dt = max(0.0, now - self._dialogue_followup_last_ts)
        self._dialogue_followup_last_ts = now
        self._dialogue_followup_remaining = max(0.0, self._dialogue_followup_remaining - dt)

    def dialogue_followup_remaining_sec(self) -> int:
        if not self.is_dialogue_followup_open():
            return 0
        self._advance_dialogue_followup_clock()
        return max(0, min(8, int(math.ceil(self._dialogue_followup_remaining))))

    def open_dialogue_followup_window(self, seconds: int = 8) -> bool:
        if not self.can_open_dialogue_followup_window():
            self.close_dialogue_followup_window()
            return False
        if self.desktop.is_command_window_open():
            self.desktop.close_command_window(reset_duck=False)
        self._dialogue_followup_open = True
        self._dialogue_followup_paused = False
        self._dialogue_followup_remaining = float(max(1, min(8, int(seconds))))
        self._dialogue_followup_last_ts = float(self._dialogue_followup_clock())
        self._dialogue_followup_pending_after_speak = False
        if not self._dialogue_followup_timer.isActive():
            self._dialogue_followup_timer.start()
        self.state.dialogue_followup_active = True
        self.state.dialogue_followup_remaining_sec = int(math.ceil(self._dialogue_followup_remaining))
        self._apply_all()
        if (
            self.desktop.standby
            and not self.desktop.exiting
            and self.desktop.worker is not None
            and self.desktop.stop_event is not None
            and getattr(self.desktop.stop_event, "kind", "") == "address"
        ):
            # Preempt deaf-to-unprefixed-speech address worker (Race A) so mic switches cleanly to listen
            self.desktop.client.voice.listener = None
            self.desktop.ticket = None
            self.desktop.stop_event.set()
            self.desktop.refresh_audio()
            self.desktop.schedule_resume(30)
        elif self.desktop.standby and not self.desktop.exiting and self.desktop.worker is None:
            self.desktop.schedule_resume(30)
        return True

    def _open_dialogue_followup_listen(self) -> bool:
        if not self.is_dialogue_followup_open() or self.desktop.stopping() or self.desktop.worker is not None:
            return False
        rem = float(self.dialogue_followup_remaining_sec())
        if rem <= 0.25:
            self.close_dialogue_followup_window()
            return False
        slice_sec = max(1, min(8, int(math.ceil(rem))))
        opts = dict(self.desktop.options, seconds=slice_sec, finish_phrase=True, ergonomic_chain=True)
        self.desktop.warm_edge_socket_if_ready()
        self.desktop.client.voice.awaiting = None
        self._dialogue_followup_listening = True
        self.desktop.audio("listen", lambda cancel: self.desktop.speech.hear(opts, cancel, choices=False), wake=False)
        if self.desktop.worker is None:
            self._dialogue_followup_listening = False
            return False
        return True

    def pause_dialogue_followup_window(self) -> None:
        if not self._dialogue_followup_open:
            return
        self._advance_dialogue_followup_clock()
        self._dialogue_followup_paused = True
        self._dialogue_followup_last_ts = float(self._dialogue_followup_clock())

    def close_dialogue_followup_window(self) -> None:
        was_open = self._dialogue_followup_open or self.state.dialogue_followup_active
        self._dialogue_followup_open = False
        self._dialogue_followup_paused = False
        self._dialogue_followup_remaining = 0.0
        self._dialogue_followup_last_ts = 0.0
        self._dialogue_followup_pending_after_speak = False
        if self._dialogue_followup_timer.isActive():
            self._dialogue_followup_timer.stop()
        self.state.dialogue_followup_active = False
        self.state.dialogue_followup_remaining_sec = 0
        if was_open and not self._shut_down and not self.desktop.exiting:
            self._apply_all()

    def on_voice_speak_completed(self, result) -> None:
        if not self._dialogue_followup_pending_after_speak:
            return
        self._dialogue_followup_pending_after_speak = False
        if result is None or self._cognitive_active:
            return
        if self.can_open_dialogue_followup_window():
            self.open_dialogue_followup_window(8)

    def _tick_dialogue_followup(self) -> None:
        if not self.is_dialogue_followup_open():
            if self._dialogue_followup_open or self._dialogue_followup_timer.isActive():
                self.close_dialogue_followup_window()
            return
        self._advance_dialogue_followup_clock()
        if self._dialogue_followup_paused or self._cognitive_active:
            return
        if self._dialogue_followup_remaining <= 0.0:
            was_listening = bool(
                self._dialogue_followup_listening
                and self.desktop.worker is not None
                and self.desktop.stop_event is not None
                and getattr(self.desktop.stop_event, "kind", "") == "listen"
            )
            self._dialogue_followup_listening = False
            self.close_dialogue_followup_window()
            if was_listening:
                self.desktop.ticket = None
                self.desktop.client.voice.window = None
                self.desktop.stop_event.set()
                self.desktop.refresh_audio()
            elif self.desktop.worker is None and self.desktop.standby:
                self.desktop.schedule_resume(40)
            return
        rem_sec = int(math.ceil(self._dialogue_followup_remaining))
        if rem_sec != self.state.dialogue_followup_remaining_sec or not self.state.dialogue_followup_active:
            self.state.dialogue_followup_active = True
            self.state.dialogue_followup_remaining_sec = rem_sec
            self._apply_all()

    def start_cognitive_voice_turn(
        self,
        prompt: str,
        *,
        source: str = "voice",
        diag_context: str = "",
        speaker_name: str = "",
        speaker_role: str = "",
    ) -> bool:
        """Launch non-blocking System 2 voice dialogue turn with sentence-streaming ESpeech TTS and instant Stop."""
        from queue import Queue
        from skynet import voice as skynet_voice
        from skynet.nlu.cognitive_core_v2 import (
            VoiceSentenceChunker,
            resolve_active_tts_voice_gender_v2,
            strip_markdown_for_voice_v2,
            voice_history_message_limit_v2,
        )

        clean_prompt = str(prompt or "").strip()
        cog = getattr(self, "cognitive_core", None)
        if not clean_prompt or cog is None or self._shut_down or self.desktop.exiting:
            return False

        self.cancel_cognitive_voice_turn()
        self._dialogue_followup_pending_after_speak = False
        self._cognitive_audio_inflight_run_id = 0
        self._cognitive_audio_done_run_id = 0
        if self.desktop.is_command_window_open():
            self.desktop.close_command_window(reset_duck=False)
        self._cognitive_run_id += 1
        run_id = self._cognitive_run_id
        self._cognitive_active = True
        self._cognitive_prompt = clean_prompt
        self._cognitive_source = source or "voice"
        self._cognitive_text_acc = ""
        self._cognitive_last_ui_ts = 0.0
        self._last_cognitive_voice_sentences = []
        cancel_ev = threading.Event()
        sentence_q: Queue = Queue()
        self._cognitive_cancel_event = cancel_ev
        self._cognitive_sentence_q = sentence_q

        self.state.quick_actions = []
        self.state.voice_suggestion = None
        self.state.teachable_phrase = None
        self.state.last_user_text = clean_prompt
        self.state.last_result_text = "Думаю…"
        self.state.add_journal(clean_prompt, "Диалог с Ядром", "info", "Генерирую ответ…", source=source)
        skynet_voice.trace_log(
            "[ЯДРО v2 · ДИАЛОГ]",
            f"голосовой ход ({source}): «{clean_prompt[:140]}»"
            + (" [самодиагностика]" if diag_context else ""),
        )

        sp_mode = self.desktop.get_spoken_mode()
        will_speak = (sp_mode == "always") or (sp_mode == "voice_only" and (source == "voice"))
        allow_audio = (not self.desktop.smoke) or bool(getattr(self, "_allow_cognitive_audio_in_smoke", False))
        if will_speak and allow_audio:
            self._cognitive_audio_inflight_run_id = run_id
            opts = self._build_voice_tts_options()
            if self.desktop.worker is not None and self.desktop.stop_event is not None:
                kind = getattr(self.desktop.stop_event, "kind", "")
                if kind == "address":
                    self.desktop.client.voice.listener = None
                elif kind == "listen":
                    self.desktop.client.voice.window = None
                    if hasattr(self.desktop.client.voice, "discard_preview"):
                        self.desktop.client.voice.discard_preview()
                elif kind in ("speak", "preview"):
                    self.desktop.skip_reply.setEnabled(False)
                self.desktop.ticket = None
                self.desktop.stop_event.set()
                self.desktop.refresh_audio()
            self._attach_cognitive_stream_audio(run_id, sentence_q, opts, cancel_ev, retries_left=30)

        self._apply_all()

        if self._last_gaming_load_level == "heavy_3d" or bool(getattr(self, "_last_gaming_guard_parked", False)):
            gaming_flag: bool | None = True
        elif self.desktop.smoke:
            gaming_flag = False
        else:
            gaming_flag = None
        llm_ctx_size = int(self.desktop.options.get("llm_ctx_size") or 4096)
        eff_backend = ""
        try:
            eff_backend = str(cog.resolve_effective_backend(gaming_active=gaming_flag) or "")
        except Exception:
            eff_backend = ""
        hist_lim = voice_history_message_limit_v2(llm_ctx_size, backend=eff_backend)
        history_copy = list(self._cognitive_voice_history[-hist_lim:])

        tts_sink = self._cognitive_tts_sink
        mem_prompt = ""
        web_enabled = True
        if not self.desktop.host.closed:
            prof_p = self.desktop.host.profile.path
            try:
                from skynet.nlu.cognitive_core_v2 import load_chat_ui_prefs

                web_enabled = bool(load_chat_ui_prefs(prof_p).get("web_search", True))
            except Exception:
                web_enabled = True
            try:
                from skynet.nlu.cognitive_memory_v2 import CognitiveMemoryStoreV2

                mem_prompt = CognitiveMemoryStoreV2(prof_p).build_memory_prompt_context(
                    clean_prompt,
                    top_k=10,
                    max_chars=1000,
                )
            except Exception:
                mem_prompt = ""
        use_web_voice = False
        web_query_voice = clean_prompt
        if web_enabled and not diag_context:
            try:
                from skynet.nlu.web_grounding_v2 import resolve_contextual_web_query_v2

                use_web_voice, web_query_voice = resolve_contextual_web_query_v2(clean_prompt, history_copy)
            except Exception:
                use_web_voice = False
                web_query_voice = clean_prompt
        smoke_flag = bool(self.desktop.smoke)
        web_fetcher = getattr(self, "_web_fetcher_fn", None)
        eff_voice_reg = self.effective_voice_register()
        eff_voice_opts = dict(self.desktop.options)
        eff_voice_gender = resolve_active_tts_voice_gender_v2(eff_voice_opts)
        eff_spk_name = str(speaker_name or "").strip()
        eff_spk_role = str(speaker_role or "").strip().lower()
        voice_max_tok = 96 if eff_voice_reg == "gaming" else (128 if eff_voice_reg == "night" else 160)

        def _worker() -> None:
            chunker = VoiceSentenceChunker(min_chars=24, max_chars=220, gender=eff_voice_gender)
            sent_list: list[str] = []
            web_prompt = ""
            if use_web_voice and not cancel_ev.is_set():
                try:
                    from skynet.nlu.web_grounding_v2 import fetch_web_grounding_v2

                    w_res = fetch_web_grounding_v2(
                        web_query_voice,
                        smoke=smoke_flag,
                        fetcher_fn=web_fetcher,
                    )
                    if w_res.ok and w_res.context_text:
                        web_prompt = w_res.context_text
                        skynet_voice.trace_log(
                            "[ЯДРО v2 · СВЕЖИЙ ПОИСК]",
                            f"получена справка ({w_res.source_provider}, домены={', '.join(w_res.domains[:4])})",
                        )
                except Exception:
                    pass

            def _emit_sentence(s: str) -> None:
                if cancel_ev.is_set() or not s:
                    return
                sent_list.append(s)
                self._last_cognitive_voice_sentences.append(s)
                sentence_q.put(s)
                if callable(tts_sink):
                    try:
                        tts_sink(s)
                    except Exception:
                        pass

            def _on_delta(tok: str) -> None:
                if cancel_ev.is_set():
                    return
                self._cognitive_bridge.delta.emit(run_id, tok)
                for s in chunker.feed(tok):
                    _emit_sentence(s)

            try:
                reply = cog.generate_stream(
                    clean_prompt,
                    mode="voice",
                    history=history_copy,
                    thinking=False,
                    diag_context=diag_context,
                    memory_context=mem_prompt,
                    web_context=web_prompt,
                    speaker_name=eff_spk_name,
                    speaker_role=eff_spk_role,
                    voice_register=eff_voice_reg,
                    voice_options=eff_voice_opts,
                    gaming_active=gaming_flag,
                    on_delta=_on_delta,
                    cancel_event=cancel_ev,
                    max_tokens=voice_max_tok,
                )
                if not cancel_ev.is_set():
                    for s in chunker.flush():
                        _emit_sentence(s)
                    if not sent_list and reply.ok and reply.text:
                        cleaned_all = strip_markdown_for_voice_v2(reply.text, gender=eff_voice_gender)
                        if cleaned_all:
                            _emit_sentence(cleaned_all)
            except Exception as exc:
                from skynet.nlu.cognitive_core_v2 import CognitiveReply

                reply = CognitiveReply(ok=False, error=f"{type(exc).__name__}: {exc}")
            finally:
                sentence_q.put(None)
            self._cognitive_bridge.finished.emit(run_id, reply)

        t = threading.Thread(target=_worker, name=f"skynet-cog-voice-{run_id}", daemon=True)
        self._cognitive_thread = t
        t.start()
        return True

    def _on_cognitive_voice_delta(self, run_id: int, tok: str) -> None:
        if run_id != self._cognitive_run_id or not self._cognitive_active:
            return
        from skynet.nlu.cognitive_core_v2 import (
            resolve_active_tts_voice_gender_v2,
            strip_markdown_for_voice_v2,
        )

        self._cognitive_text_acc += str(tok or "")
        now_m = time.monotonic()
        if (now_m - self._cognitive_last_ui_ts) >= 0.04:
            self._cognitive_last_ui_ts = now_m
            eff_g = resolve_active_tts_voice_gender_v2(dict(self.desktop.options))
            clean = strip_markdown_for_voice_v2(self._cognitive_text_acc, gender=eff_g)
            if clean:
                self.state.last_result_text = clean
                self._apply_all()

    def _on_cognitive_voice_finished(self, run_id: int, reply) -> None:
        if run_id != self._cognitive_run_id:
            return
        from skynet import voice as skynet_voice
        from skynet.nlu.cognitive_core_v2 import (
            resolve_active_tts_voice_gender_v2,
            save_cognitive_voice_history_v2,
            strip_markdown_for_voice_v2,
            voice_history_message_limit_v2,
        )

        self._cognitive_active = False
        prompt_txt = self._cognitive_prompt
        src = self._cognitive_source
        if getattr(reply, "cancelled", False):
            self.close_dialogue_followup_window()
            skynet_voice.trace_log("[ЯДРО v2 · ДИАЛОГ]", "голосовой ответ прерван владельцем (0 договариваний)")
            self.poll_voice(force=True)
            return
        if getattr(reply, "ok", False) and str(getattr(reply, "text", "") or "").strip():
            eff_g = resolve_active_tts_voice_gender_v2(dict(self.desktop.options))
            clean_ans = strip_markdown_for_voice_v2(str(reply.text), gender=eff_g)
            self.state.last_result_text = clean_ans
            self.state.update_pending_journal_or_add(
                prompt_txt,
                f"Ядро · {getattr(reply, 'badge_label', '') or getattr(reply, 'model_name', 'Qwen3')}",
                "ok",
                clean_ans,
                source=src,
            )
            llm_ctx_size = int(self.desktop.options.get("llm_ctx_size") or 4096)
            store_lim = voice_history_message_limit_v2(llm_ctx_size)
            self._cognitive_voice_history.append({"role": "user", "content": prompt_txt})
            self._cognitive_voice_history.append({"role": "assistant", "content": clean_ans})
            if len(self._cognitive_voice_history) > store_lim:
                del self._cognitive_voice_history[:-store_lim]
            if not self.desktop.host.closed:
                try:
                    save_cognitive_voice_history_v2(
                        self.desktop.host.profile.path,
                        self._cognitive_voice_history,
                        max_messages=store_lim,
                    )
                except (OSError, ValueError):
                    pass
            skynet_voice.trace_log(
                "[ЯДРО v2 · ДИАЛОГ]",
                f"ответ готов ({getattr(reply, 'backend', '')}, ttft={getattr(reply, 'ttft_ms', 0.0):.0f} мс, "
                f"{getattr(reply, 'tok_per_sec', 0.0):.1f} tok/s): «{clean_ans[:140]}»",
            )
            # Arm or open safe 8 s Live Dialogue Follow-Up Window strictly after voice reply
            if src == "voice" and self.can_open_dialogue_followup_window():
                audio_still_inflight = bool(
                    self._cognitive_audio_inflight_run_id == run_id
                    and self._cognitive_audio_done_run_id != run_id
                )
                speaking_now = bool(
                    self.desktop.worker is not None
                    and self.desktop.stop_event is not None
                    and getattr(self.desktop.stop_event, "kind", "") == "speak"
                )
                if audio_still_inflight or speaking_now:
                    self._dialogue_followup_pending_after_speak = True
                else:
                    self.open_dialogue_followup_window(8)
        else:
            self.close_dialogue_followup_window()
            err = str(getattr(reply, "error", "") or "")
            fallback = self._pick_unrecognized_command_reply()
            self.state.last_result_text = fallback
            self.state.update_pending_journal_or_add(prompt_txt, "Не распознано", "warn", fallback, source=src)
            skynet_voice.trace_log("[ЯДРО v2 · ДИАЛОГ]", f"ошибка/фолбэк ({err}) -> «{fallback}»")
        self._apply_all()
        self.poll_voice(force=True)

    def _poll_gaming_vram_guard(self, *, now: float | None = None, force: bool = False) -> bool:
        """3-tier Intelligent Game Guard ('none' | 'light_3d' | 'heavy_3d') by VRAM headroom & GPU %."""
        if not force:
            if self.desktop.smoke or QApplication.platformName().lower() != "windows":
                return False
        now_m = time.monotonic() if now is None else float(now)
        if not force and (now_m - self._last_gaming_guard_check) < 2.5:
            return False
        self._last_gaming_guard_check = now_m
        from skynet.nlu.reply_variants_v2 import detect_gaming_foreground, detect_running_game_process_v2

        bg_game = detect_running_game_process_v2()
        is_game = bool(detect_gaming_foreground() or bg_game)
        game_level = self._current_gaming_load_level(game_active=is_game) if is_game else "none"
        self._last_gaming_load_level = game_level
        self._last_gaming_guard_parked = game_level == "heavy_3d"
        parked_any = False

        # SHIELD 3: immediately close live dialogue follow-up window upon any 3D game launch (light_3d or heavy_3d)
        if game_level != "none" and self._dialogue_followup_open:
            self.close_dialogue_followup_window()

        speech = getattr(self.desktop, "speech", None)
        if (
            game_level in ("light_3d", "heavy_3d")
            and speech is not None
            and hasattr(speech, "has_active_gpu_daemons")
            and speech.has_active_gpu_daemons()
        ):
            if speech.park_gpu_daemons_async():
                parked_any = True

        lp_seed = getattr(self, "learning_page", None)
        if lp_seed is not None and hasattr(lp_seed, "on_external_gaming_load"):
            if lp_seed.on_external_gaming_load(game_level):
                parked_any = True

        cog = getattr(self, "cognitive_core", None)
        if cog is not None:
            if game_level == "heavy_3d":
                if cog.is_gpu_active() and cog.park_async(only_gpu=True):
                    parked_any = True
                    try:
                        from skynet import voice as skynet_voice

                        skynet_voice.trace_log(
                            "[GPU · ИГРОВОЙ СТОРОЖ]",
                            "тяжёлая 3D-игра (heavy_3d) — парковка: Cognitive Core GPU -> 0.0 MiB",
                        )
                    except Exception:
                        pass
            elif game_level == "light_3d":
                if hasattr(cog, "set_light_game_idle_park"):
                    cog.set_light_game_idle_park(True)
            else:
                if hasattr(cog, "set_light_game_idle_park"):
                    cog.set_light_game_idle_park(False)
        return parked_any

    def _run_startup_prewarm(self) -> None:
        if self._shut_down or self.desktop.exiting or not self._active:
            return
        if self.desktop.smoke or QApplication.platformName().lower() != "windows":
            return
        if self.desktop.options.get("gpu_idle_park_sec", 1200) in (30, 60):
            return
        speech = getattr(self.desktop, "speech", None)
        if speech is not None and hasattr(speech, "prewarm_local_engines_async"):
            speech.prewarm_local_engines_async(include_tts=False)

    def _maybe_prewarm_tts_smart(self, *, reason: str = "") -> bool:
        """Non-blocking smart pre-warm/wake of local ESpeech TTS strictly on Tier 3 AC desktops."""
        if self._shut_down or self.desktop.exiting or not self._active:
            return False
        if self.desktop.smoke or QApplication.platformName().lower() != "windows":
            return False
        if os.environ.get("SKYNETVS_DISABLE_TIER3_TTS_PREWARM") == "1":
            return False
        if not bool(self.desktop.options.get("local_neural_tts", True)):
            return False
        if self.desktop.get_spoken_mode() == "off":
            return False
        raw_idle = self.desktop.options.get("gpu_idle_park_sec", 1200)
        try:
            idle_sec = int(raw_idle)
        except (TypeError, ValueError):
            idle_sec = 1200
        if idle_sec in (30, 60):
            return False
        is_gaming = bool(getattr(self, "_last_gaming_guard_parked", False))
        if is_gaming and reason != "tier3_idle_boot":
            return False
        if bool(getattr(self, "_on_battery", False)):
            return False
        if int(getattr(self, "_hw_tier", 0)) < 3:
            return False
        speech = getattr(self.desktop, "speech", None)
        if speech is None or not hasattr(speech, "local_neural_engine"):
            return False
        try:
            eng = speech.local_neural_engine()
            if is_gaming:
                try:
                    return bool(eng.prewarm_async(gaming_active=True, start_parked=True))
                except TypeError:
                    return False
            from skynet.nlu.tts_local_v2 import UNIVERSAL_UPDATE_ANNOUNCE_PHRASE
            from skynet.profile import tts_cache_dir

            acoustics = str(self.desktop.options.get("voice_acoustics") or "mainframe_hall").strip().lower()
            speed = int(self.desktop.options.get("speed", 100))
            disk_dir = None if self.desktop.host.closed else tts_cache_dir(self.desktop.host.profile.path)
            try:
                return bool(
                    eng.prewarm_async(
                        gaming_active=False,
                        start_parked=False,
                        precached_phrases=(UNIVERSAL_UPDATE_ANNOUNCE_PHRASE,),
                        acoustics=acoustics,
                        speed=speed,
                        disk_dir=disk_dir,
                    )
                )
            except TypeError:
                return bool(eng.prewarm_async())
        except Exception:
            return False

    def _maybe_prewarm_tts_on_vad_onset(self, *, now: float | None = None) -> bool:
        """Early non-blocking TTS prewarm on live speech onset in continuous Mic.ADDRESS standby."""
        if self.state.voice_state.mic != Mic.ADDRESS:
            return False
        if bool(getattr(self, "_last_gaming_guard_parked", False)):
            return False
        if bool(getattr(self, "_on_battery", False)):
            return False
        if int(getattr(self, "_hw_tier", 0)) < 3:
            return False
        lvl = float(getattr(self.state, "mic_level", 0.0) or 0.0)
        db = float(getattr(self.state, "mic_db", -60.0) or -60.0)
        if not (lvl >= 0.08 or db >= -34.0):
            return False
        now_m = time.monotonic() if now is None else float(now)
        if (now_m - self._last_vad_prewarm_ts) < 25.0:
            return False
        speech = getattr(self.desktop, "speech", None)
        if speech is None:
            return False
        existing_eng = getattr(speech, "_local_neural_engine", None)
        if existing_eng is not None:
            daemon = getattr(existing_eng, "daemon", None)
            if daemon is not None and callable(getattr(daemon, "is_gpu_active", None)):
                try:
                    if daemon.is_gpu_active():
                        return False
                except Exception:
                    pass
        self._last_vad_prewarm_ts = now_m
        return self._maybe_prewarm_tts_smart(reason="vad_speech_onset")

    def _poll_live_dictation_stream(self) -> bool:
        d = self.desktop
        if d.host.closed or not d.host.dictating():
            return False
        stop_ev = getattr(d, "stop_event", None)
        ticket = getattr(d, "ticket", None)
        if not ticket or stop_ev is None or getattr(stop_ev, "kind", "") != "listen":
            return False
        speech = getattr(d, "speech", None)
        poll_fn = getattr(speech, "poll_live_dictation_partial", None)
        if not callable(poll_fn):
            return False
        item = poll_fn()
        if item is None:
            return False
        _utt_seq, tick_seq, partial_text, _decode_ms = item
        if self._live_dictation_stream_ticket != ticket:
            self._live_dictation_stream_ticket = str(ticket)
            self._live_dictation_stream_ticks = 0
        res = d.client.invoke("stream_field", ticket, int(tick_seq), str(partial_text))
        if isinstance(res, dict) and res.get("status") in ("STREAMED", "ROLLED_BACK"):
            self._live_dictation_stream_ticks += 1
        if partial_text:
            self.state.last_result_text = f"Живая диктовка: «{partial_text}…»"
            return True
        if isinstance(res, dict) and res.get("status") == "ROLLED_BACK":
            self.state.last_result_text = "Живая диктовка: ожидание речи…"
            return True
        return False

    def _read_ui_voice_state(self) -> VoiceState:
        raw_vs = self.desktop.voice_state()
        d = self.desktop
        in_live_dictation = (
            not d.host.closed
            and bool(d.host.dictating())
            and bool(d.standby)
            and not bool(d.exiting)
            and not bool(d.stopping())
        )
        if not in_live_dictation:
            self._last_dictation_command_ts = 0.0
            self._dictation_hold_active = False
            return raw_vs
        now = time.monotonic()
        if raw_vs == VoiceState(Core.RECEIVING, Mic.COMMAND, raw_vs.input_release_unconfirmed):
            self._last_dictation_command_ts = now
            self._dictation_hold_active = False
            return raw_vs
        if (
            self._last_dictation_command_ts > 0.0
            and (now - self._last_dictation_command_ts) < 0.26
            and raw_vs.core in (Core.IDLE, Core.STANDBY)
            and raw_vs.mic == Mic.OFF
        ):
            self._dictation_hold_active = True
            return VoiceState(Core.RECEIVING, Mic.COMMAND, raw_vs.input_release_unconfirmed)
        self._dictation_hold_active = False
        return raw_vs

    def _read_ui_mic_level(self) -> tuple[float, float]:
        if self._dictation_hold_active:
            return (0.0, -60.0)
        return self.desktop.mic_level()

    def poll_voice(self, *, force: bool = False) -> bool:
        self._poll_gaming_vram_guard()
        self._poll_power_status()
        live_stream_changed = self._poll_live_dictation_stream()
        rec_changed = self._sync_real_recording()
        unread = self.state.unread_count
        if not self.desktop.host.closed:
            try:
                unread = sum(1 for r in self.desktop.host.world.notices() if r.status == "due")
            except Exception:
                pass
        unread_changed = unread != self.state.unread_count
        self.state.unread_count = unread
        cw_active, cw_rem, cw_paused = self.desktop.command_window_status()
        cw_changed = (
            cw_active != self.state.command_window_active
            or cw_rem != self.state.command_window_remaining_sec
            or cw_paused != self.state.command_window_paused
        )
        self.state.command_window_active = cw_active
        self.state.command_window_remaining_sec = cw_rem
        self.state.command_window_paused = cw_paused
        df_active = self.is_dialogue_followup_open()
        df_rem = self.dialogue_followup_remaining_sec() if df_active else 0
        df_changed = (
            df_active != self.state.dialogue_followup_active
            or df_rem != self.state.dialogue_followup_remaining_sec
        )
        self.state.dialogue_followup_active = df_active
        self.state.dialogue_followup_remaining_sec = df_rem
        dict_active = False
        if not self.desktop.host.closed:
            try:
                dict_active = bool(self.desktop.host.dictating())
            except Exception:
                dict_active = False
        dict_changed = dict_active != bool(getattr(self.state, "dictation_active", False))
        self.state.dictation_active = dict_active
        prev_mic = self.state.voice_state.mic
        updated = super().poll_voice(
            force=force or rec_changed or unread_changed or cw_changed or df_changed or dict_changed or live_stream_changed
        )
        cur_mic = self.state.voice_state.mic
        if cur_mic in (Mic.ADDRESS, Mic.COMMAND) and cur_mic != prev_mic:
            if cur_mic == Mic.COMMAND:
                lp_seed = getattr(self, "learning_page", None)
                if lp_seed is not None and hasattr(lp_seed, "on_external_voice_activity"):
                    lp_seed.on_external_voice_activity()
            self._maybe_prewarm_tts_smart(
                reason="mic_address" if cur_mic == Mic.ADDRESS else "mic_command"
            )
        elif cur_mic == Mic.ADDRESS:
            if self._maybe_prewarm_tts_on_vad_onset():
                lp_seed = getattr(self, "learning_page", None)
                if lp_seed is not None and hasattr(lp_seed, "on_external_voice_activity"):
                    lp_seed.on_external_voice_activity()
        if hasattr(self, "_stage_telemetry_timer"):
            want_tel = self._should_poll_stage_telemetry()
            if want_tel != self._stage_telemetry_timer.isActive():
                self._sync_stage_telemetry_timer(sample_now=want_tel)
        if updated and hasattr(self, "diagnostics_page"):
            self.diagnostics_page.update_from_state(self.state)
        return updated

    def _restore_ducked_before_close(self, card_id: str, dec_before) -> int:
        if dec_before is None or dec_before.nonce != card_id:
            return 0
        if dec_before.skill not in ("CLOSE_APP", "CLOSE_ACTIVE_WINDOW"):
            return 0
        ducker = getattr(self.desktop, "ducker", None)
        if ducker is None:
            return 0
        close_pid: int | None = None
        close_exe = ""
        pending = getattr(self.desktop.host, "pending", None)
        if (
            isinstance(pending, tuple)
            and len(pending) >= 4
            and pending[0] == card_id
            and pending[2] == "windows"
            and isinstance(pending[3], tuple)
            and len(pending[3]) >= 5
        ):
            plan = pending[3][-1]
            raw_state = getattr(plan, "state", None)
            if (
                isinstance(raw_state, list)
                and len(raw_state) == 3
                and isinstance(raw_state[0], list)
            ):
                raw_state = raw_state[0]
            if (
                isinstance(raw_state, list)
                and len(raw_state) >= 3
                and isinstance(raw_state[0], (list, tuple))
                and len(raw_state[0]) >= 5
            ):
                target = raw_state[0]
                try:
                    p_val = int(target[1])
                    if p_val > 0:
                        close_pid = p_val
                except (TypeError, ValueError):
                    pass
                close_exe = str(raw_state[2] or target[4] or "")
        if not close_exe:
            lines = [ln.strip() for ln in str(getattr(dec_before, "target_full", "") or "").splitlines() if ln.strip()]
            if lines and lines[-1].casefold().endswith(".exe"):
                close_exe = lines[-1]
        if close_pid is None and not close_exe:
            return 0
        try:
            return int(ducker.restore_before_app_close(pid=close_pid, exe_name=close_exe))
        except Exception:
            return 0

    def approve_decision(self, card_id: str, *, source: str = "text") -> None:
        self._last_approved_decision = None
        dec_before = self.state.pending_decision
        is_lock_screen = (
            dec_before is not None
            and dec_before.nonce == card_id
            and dec_before.skill == "LOCK_SCREEN"
        )
        lock_was_standby = False
        if is_lock_screen:
            if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic":
                lock_was_standby = bool(self.desktop.standby)
                self.desktop.pause_audio_for_lock(join_timeout=0.6)
            else:
                self.desktop.stop_audio()
        elif (
            dec_before is not None
            and dec_before.nonce == card_id
            and dec_before.skill in ("CLOSE_APP", "CLOSE_ACTIVE_WINDOW")
        ):
            self._restore_ducked_before_close(card_id, dec_before)
        was_queue_ask = self._queue_state == "paused_ask"
        queue_step_txt = self._current_queue_step_text() if was_queue_ask else ""
        try:
            super().approve_decision(card_id, source=source)
            if dec_before is not None and dec_before.skill == "EXPORT_RECORDING":
                self.desktop.port.export_item = self.desktop.port.export_destination = self.desktop.port.export_folder = None
            approved = self._last_approved_decision
            self._last_approved_decision = None
            if approved is not None:
                dec, outcome = approved
                raw = getattr(outcome, "raw", None) or {}
                if was_queue_ask:
                    if not self.desktop.host.closed:
                        self.state.unread_count = self.reminders_page.refresh(force=True)
                        self.learning_page.refresh()
                        self.desktop.refresh_facts()
                    if outcome.kind == "waiting":
                        self._queue_state = "waiting_bg"
                        self._enter_waiting(raw, command=queue_step_txt or dec.command, source=self._queue_source)
                        self._set_queue_waiting_label()
                        self._apply_all()
                    elif outcome.kind in ("completed", "submitted"):
                        skill = str(raw.get("skill") or raw.get("action") or dec.skill or "")
                        step_msg = str(outcome.message or "")
                        self._trace_execution(skill, str(raw.get("status") or outcome.kind.upper()), step_msg)
                        spoken_ans = self._spoken_answer_for_queue_step(skill, raw, step_msg)
                        self._on_queue_step_succeeded(
                            queue_step_txt or dec.command,
                            skill=skill,
                            message=step_msg,
                            spoken_answer=spoken_ans,
                        )
                    else:
                        self._trace_execution(
                            str(raw.get("skill") or dec.skill or ""),
                            str(raw.get("status") or "REFUSED"),
                            str(outcome.message or "Действие не выполнено."),
                            code=str(raw.get("code") or ""),
                        )
                        self._stop_queue_on_failure(
                            queue_step_txt or dec.command,
                            str(outcome.message or "Действие не выполнено."),
                        )
                    return
                if outcome.kind != "waiting":
                    raw_status = str(raw.get("status") or outcome.kind.upper())
                    self._trace_execution(
                        str(raw.get("skill") or raw.get("action") or dec.skill or ""),
                        "REFUSED" if raw_status == "DENIED" else raw_status,
                        str(outcome.message or raw.get("message") or ""),
                        code=str(raw.get("code") or ""),
                    )
                if outcome.kind == "waiting":
                    self._enter_waiting(raw, command=dec.command, source=source)
                elif dec.code == "learn" and raw.get("status") == "LEARNED":
                    if dec.command.startswith("Личная фраза"):
                        self.learning_page.phrase_input.clear()
                        self.learning_page.note_label.setText("Фраза сохранена в текущем контексте.")
                    elif dec.command.startswith("Запомнить"):
                        self.learning_page.short_name.clear()
                        self.learning_page.note_label.setText("Короткое имя сохранено в текущем контексте.")
                if raw.get("skill", "").startswith("AUDIO_OUTPUT_"):
                    try:
                        self.desktop.enumerate_outputs()
                    except Exception:
                        pass
                will_speak = False
                if outcome.kind != "waiting" and not (
                    raw.get("skill", "").startswith("AUDIO_OUTPUT_") and raw.get("status") == "UNKNOWN"
                ):
                    will_speak = bool(source and raw and self.desktop.should_speak_result(raw, source=source))
                    if will_speak:
                        skill = str(raw.get("skill") or raw.get("action") or "")
                        if raw.get("status") == "SUCCEEDED" and self.desktop.mark_unduck_after_reply(skill):
                            pass
                        else:
                            self.desktop._command_window_suppress_duck = False
                            self.desktop._unduck_after_reply = False
                    self._maybe_speak(raw, outcome.message, source=source)
                self._finish_command_window_after_outcome(raw, outcome, will_speak=will_speak, reschedule=True)
            # Keep real pages synchronized right after approval (reminders, learning, diagnostics)
            if not self.desktop.host.closed:
                self.state.unread_count = self.reminders_page.refresh(force=True)
                self.learning_page.refresh()
                self.desktop.refresh_facts()
                self._apply_all()
        finally:
            if (
                is_lock_screen
                and lock_was_standby
                and self.desktop.standby
                and not self.desktop.exiting
                and not self.desktop.host.closed
                and self.desktop.worker is None
            ):
                self.desktop.resume_audio()

    def reject_decision(self, card_id: str, *, source: str = "text") -> None:
        dec_before = self.state.pending_decision
        was_queue_ask = self._queue_state == "paused_ask"
        queue_step_txt = self._current_queue_step_text() if was_queue_ask else ""
        super().reject_decision(card_id, source=source)
        if dec_before is not None and self.state.pending_decision is None:
            self._trace_execution(dec_before.skill, "REFUSED", "Отменено владельцем.", code="cancelled")
            if dec_before.skill == "EXPORT_RECORDING":
                self.desktop.port.export_item = self.desktop.port.export_destination = self.desktop.port.export_folder = None
                self._pending_export_dest_name = ""
            if was_queue_ask:
                self._stop_queue_on_failure(
                    queue_step_txt or dec_before.command,
                    "Отменено владельцем.",
                    cancelled=True,
                )
                return
            if source == "voice" and self.desktop.get_spoken_mode() != "off":
                self.desktop.speak_reply(self._pick_shell_variant("cancelled", "Отменено."))
            elif self.desktop.is_command_window_open():
                self.desktop.client.voice.awaiting = None
                self.desktop.reset_command_window_timer()
                if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                    self.desktop.schedule_resume(80)

    def _on_expanded_close(self, event) -> None:
        d = self.desktop
        if (
            not d.exiting
            and d.options.get("tray")
            and d.tray.isVisible()
            and not d.port.recorder.proc
            and not d.starting_capture()
        ):
            if d.client.voice.sample:
                d.stop_audio()
            self.hide_surfaces()
            event.ignore()
            return
        event.accept()
        if not d.exiting:
            d.exit()

    def show_toast(self, title: str, message: str, *, duration_ms: int = SkynetToast.DEFAULT_DURATION_MS) -> SkynetToast:
        """Display the branded dark-glass non-blocking mini-toast without stealing keyboard/game focus."""
        if self._toast is None:
            self._toast = SkynetToast(None)
        self._toast.show_message(title, message, workarea=self._workarea, duration_ms=duration_ms)
        return self._toast

    def _on_tray_show_message(self, title: str, msg: str, *args, **kwargs) -> None:
        if self._active and not self.desktop.smoke:
            self.show_toast(str(title or "SkynetVS"), str(msg or ""))
            return
        orig = self._classic_tray_show_message
        if callable(orig):
            orig(title, msg, *args, **kwargs)

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.desktop.reveal()

    def _tray_open_main(self) -> None:
        if self.state.surface == SurfaceMode.EXPANDED:
            self.desktop.reveal()
        else:
            self.open_expanded("commands")

    def _tray_toggle_surface(self) -> None:
        if self.state.surface == SurfaceMode.COMPACT:
            self.open_expanded("commands")
        else:
            self.return_to_compact(collapse_to_orb=True)

    def build_tray_context_menu(self) -> QMenu:
        """Build the branded dark-glass system tray context menu (synced on aboutToShow)."""
        menu = QMenu(None)
        self._tray_actions.clear()

        act_open = menu.addAction(make_icon("expand", 14, "#c9e2de"), "Открыть SkynetVS")
        act_open.triggered.connect(lambda _c=False: self._tray_open_main())

        act_ptt = menu.addAction(make_icon("mic", 14, "#7ef5e2"), "Сказать команду (Push-to-Talk)")
        act_ptt.triggered.connect(lambda _c=False: self._on_global_hotkey())

        act_mic = menu.addAction("Дежурный микрофон")
        act_mic.setCheckable(True)
        act_mic.triggered.connect(lambda _c=False: self.request_toggle_voice())

        spoken_menu = menu.addMenu("Озвучивание ответов")
        spoken_group = QActionGroup(spoken_menu)
        spoken_group.setExclusive(True)
        spoken_actions: dict[str, object] = {}
        for label, mode in (
            ("Всегда", "always"),
            ("Только на голос", "voice_only"),
            ("Выключено", "off"),
        ):
            act = spoken_menu.addAction(label)
            act.setCheckable(True)
            act.setData(mode)
            spoken_group.addAction(act)
            act.triggered.connect(lambda _c=False, m=mode: self.set_spoken_mode(m))
            spoken_actions[mode] = act

        act_surface = menu.addAction(make_icon("sphere", 14, "#c9e2de"), "Свернуть в 3D-сферу")
        act_surface.triggered.connect(lambda _c=False: self._tray_toggle_surface())

        act_stop_rec = menu.addAction(make_icon("stop", 13, "#ffc5cc"), "Остановить запись")
        act_stop_rec.triggered.connect(lambda _c=False: self.stop_recording_modern())

        menu.addSeparator()

        act_exit = menu.addAction("Выход")
        act_exit.triggered.connect(lambda _c=False: self.request_exit())

        self._tray_actions = {
            "open": act_open,
            "ptt": act_ptt,
            "mic": act_mic,
            "spoken_menu": spoken_menu,
            "spoken_actions": spoken_actions,
            "surface": act_surface,
            "stop_rec": act_stop_rec,
            "exit": act_exit,
        }
        menu.aboutToShow.connect(self._refresh_tray_context_menu)
        self._refresh_tray_context_menu()
        return style_dark_menu(menu)

    def _refresh_tray_context_menu(self) -> None:
        acts = self._tray_actions
        if not acts:
            return
        act_mic = acts.get("mic")
        if act_mic is not None:
            act_mic.blockSignals(True)
            try:
                act_mic.setChecked(bool(self.state.voice_allowed))
            finally:
                act_mic.blockSignals(False)
        cur_spoken = str(getattr(self.state, "spoken_mode", "off") or "off")
        for mode, act in (acts.get("spoken_actions") or {}).items():
            act.blockSignals(True)
            try:
                act.setChecked(mode == cur_spoken)
            finally:
                act.blockSignals(False)
        act_surface = acts.get("surface")
        if act_surface is not None:
            if self.state.surface == SurfaceMode.COMPACT:
                act_surface.setText("Полное окно")
                act_surface.setIcon(make_icon("expand", 14, "#c9e2de"))
            else:
                act_surface.setText("Свернуть в 3D-сферу")
                act_surface.setIcon(make_icon("sphere", 14, "#c9e2de"))
        act_stop_rec = acts.get("stop_rec")
        if act_stop_rec is not None:
            act_stop_rec.setVisible(bool(self.state.recording_active))

    def _install_modern_tray(self) -> None:
        tray = getattr(self.desktop, "tray", None)
        if tray is None:
            return
        if not self._tray_hooked:
            self._classic_tray_menu = tray.contextMenu()
            try:
                tray.activated.disconnect()
            except (TypeError, RuntimeError):
                pass
            tray.activated.connect(self._on_tray_activated)
            if self._modern_tray_menu is None:
                self._modern_tray_menu = self.build_tray_context_menu()
            tray.setContextMenu(self._modern_tray_menu)
            if self._classic_tray_show_message is None:
                self._classic_tray_show_message = tray.showMessage
            tray.showMessage = self._on_tray_show_message
            self._tray_hooked = True
        else:
            if self._modern_tray_menu is not None:
                tray.setContextMenu(self._modern_tray_menu)
            self._refresh_tray_context_menu()

    def _restore_classic_tray(self) -> None:
        tray = getattr(self.desktop, "tray", None)
        if not self._tray_hooked or tray is None:
            return
        try:
            tray.activated.disconnect(self._on_tray_activated)
        except (TypeError, RuntimeError):
            pass
        tray.activated.connect(lambda _reason=None, d=self.desktop: d.reveal())
        tray.setContextMenu(self._classic_tray_menu)
        if self._classic_tray_show_message is not None:
            tray.showMessage = self._classic_tray_show_message
        self._tray_hooked = False

    def activate(self, *, surface: SurfaceMode = SurfaceMode.EXPANDED, page: str = "commands") -> None:
        self._active = True
        self._install_modern_tray()
        self._configure_local_neural_speech()
        self.state.spoken_mode = self.desktop.get_spoken_mode()
        self.state.global_hotkey = bool(self.desktop.options.get("global_hotkey", True))
        self.orb.set_animated(self._want_animated)
        if not self._system_start_logged:
            from skynet import voice as skynet_voice
            from skynet.lab_release import VERSION as _REL_VER

            self._system_start_logged = True
            prof_lbl = self.desktop.host.profile.path.name if not self.desktop.host.closed else "closed"
            stt_mode = str(getattr(self.desktop.speech, "_local_stt_mode", None) or self.desktop.options.get("stt_engine") or "auto_hybrid")
            skynet_voice.trace_log(
                "[СИСТЕМА]",
                f"старт оболочки · версия={_REL_VER} · профиль={prof_lbl} · сфера={self._orb_backend_label()} · stt={stt_mode}",
            )
        if not self._hw_profile_logged:
            from skynet import voice as skynet_voice

            self._hw_profile_logged = True
            pc_sampler = getattr(self, "_pc_hw_sampler", None)
            pc_init = pc_sampler.sample() if pc_sampler is not None else {}
            tier, _tier_lbl = self._detect_hardware_tier(pc_init)
            self._sync_power_profile(force=True)
            gpu_nm = str(pc_init.get("gpu_name") or "").strip()
            vram_gb = float(pc_init.get("gpu_vram_total_mb") or 0.0) / 1024.0
            ram_gb = float(pc_init.get("pc_ram_total_gb") or 0.0)
            if gpu_nm and vram_gb > 0.0:
                hw_part = f"{gpu_nm} · {vram_gb:.1f} ГБ VRAM, ОЗУ {ram_gb:.1f} ГБ"
            elif gpu_nm:
                hw_part = f"{gpu_nm}, ОЗУ {ram_gb:.1f} ГБ"
            else:
                hw_part = f"без дискретного GPU, ОЗУ {ram_gb:.1f} ГБ"
            pwr = self._power_status
            if pwr.get("on_battery"):
                bp = pwr.get("battery_percent")
                pwr_part = f"батарея {int(bp)}%" if isinstance(bp, int) else "батарея"
            else:
                pwr_part = "сеть AC"
            skynet_voice.trace_log(
                "[СИСТЕМА]",
                f"Профиль железа: Tier {tier} ({hw_part}) · питание: {pwr_part}",
            )
        self.settings_page.sync_from_options()
        self.windows_page.sync_from_options()
        self.learning_page.refresh()
        self.state.unread_count = self.reminders_page.refresh(force=True)
        if surface == SurfaceMode.COMPACT:
            self.return_to_compact(collapse_to_orb=True)
        else:
            self.open_expanded(page)
        if (
            not self.desktop.smoke
            and self.state.global_hotkey
            and QApplication.platformName().lower() == "windows"
        ):
            self.hotkey_manager.register(QApplication.instance())
        elif not self.state.global_hotkey:
            self.hotkey_manager.unregister(QApplication.instance())
        self.start_polling()
        self.poll_voice(force=True)
        if not self.desktop.smoke and QApplication.platformName().lower() == "windows":
            QTimer.singleShot(2200, self._run_startup_prewarm)
            QTimer.singleShot(4500, lambda: self._maybe_prewarm_tts_smart(reason="tier3_idle_boot"))

    def hide_surfaces(self) -> None:
        """Stop all hidden-state animation/polling and hide both Qt surfaces without closing Host."""
        self.stop_polling()
        if hasattr(self, "_stage_telemetry_timer"):
            self._stage_telemetry_timer.stop()
        if hasattr(self, "_pc_hw_sampler") and self._pc_hw_sampler is not None:
            self._pc_hw_sampler._last_sys_times = None
        self.orb.set_animated(False)
        self.compact.hide()
        self.expanded.hide()

    def deactivate_to_classic(self) -> None:
        self._active = False
        self._restore_classic_tray()
        if self._toast is not None:
            self._toast.hide()
        if hasattr(self.desktop.speech, "close_dictation_session"):
            self.desktop.speech.close_dictation_session()
        self.desktop.options.pop("local_neural_tts", None)
        self.desktop.options.pop("modern_female_fallback", None)
        self.desktop.speech.set_local_neural_mode(False)
        self._clear_queue_state()
        self.hotkey_manager.unregister(QApplication.instance())
        self.hide_surfaces()
        self.chat_page.shutdown()

    def reveal(self) -> None:
        self._active = True
        self.orb.set_animated(self._want_animated)
        self.start_polling()
        if self.state.surface == SurfaceMode.COMPACT:
            self.compact.show()
            self.compact.showNormal()
            self.compact.raise_()
            self.compact.activateWindow()
        else:
            self.expanded.showNormal()
            self.expanded.raise_()
            self.expanded.activateWindow()
        self.poll_voice(force=True)
        self._sync_stage_telemetry_timer(sample_now=True)

    def shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._active = False
        self._restore_classic_tray()
        if self._toast is not None:
            self._toast.hide()
            self._toast.deleteLater()
            self._toast = None
        if self._modern_tray_menu is not None:
            self._modern_tray_menu.deleteLater()
            self._modern_tray_menu = None
        try:
            from skynet import voice as skynet_voice
            from skynet.lab_release import VERSION as _REL_VER

            prof_lbl = self.desktop.host.profile.path.name if not self.desktop.host.closed else "closed"
            if bool(getattr(self.desktop, "handoff_exit", False)):
                exit_reason = "переключение слота обновления"
            elif bool(getattr(self.desktop, "restart", False)):
                exit_reason = "перезапуск помощника"
            elif bool(getattr(self.desktop, "exiting", False)):
                exit_reason = "штатный выход"
            else:
                exit_reason = "закрытие оболочки"
            skynet_voice.trace_log(
                "[СИСТЕМА]",
                f"завершение оболочки · версия={_REL_VER} · профиль={prof_lbl} · причина={exit_reason}",
            )
        except Exception:
            pass
        self.hotkey_manager.unregister(QApplication.instance())
        self.desktop.port.export_item = self.desktop.port.export_destination = self.desktop.port.export_folder = None
        if getattr(self.desktop, "modern_shell", None) is self:
            self.desktop.modern_shell = None
        self.stop_polling()
        if hasattr(self, "_stage_telemetry_timer"):
            self._stage_telemetry_timer.stop()
        if hasattr(self, "_pc_hw_sampler") and self._pc_hw_sampler is not None:
            self._pc_hw_sampler.shutdown()
        self._rec_timer.stop()
        self._voice_update_apply_timer.stop()
        self._dialogue_followup_timer.stop()
        self.close_dialogue_followup_window()
        if self._devtunnel_cancel_event is not None:
            self._devtunnel_cancel_event.set()
        if self._devtunnel_thread is not None and self._devtunnel_thread.is_alive():
            try:
                self._devtunnel_thread.join(timeout=1.5)
            except Exception:
                pass
        self._clear_queue_state()
        self.cancel_cognitive_voice_turn()
        self.orb.set_animated(False)
        if hasattr(self.learning_page, "shutdown"):
            self.learning_page.shutdown()
        self.chat_page.shutdown()
        self.tunnels_page.shutdown()
        self.settings_page.pack_view.shutdown()
        self.diagnostics_page.shutdown_trace()
        self.diagnostics_page.update_panel.shutdown()
        if hasattr(self.desktop.speech, "close_dictation_session"):
            self.desktop.speech.close_dictation_session()
        self.desktop.speech.close_local_neural()
        cog = getattr(self, "cognitive_core", None)
        if cog is not None:
            try:
                cog.close()
            except Exception:
                pass
        self.expanded._close_handler = None
        self.close_all()
