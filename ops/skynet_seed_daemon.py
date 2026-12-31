"""Headless local PyTorch CUDA/CPU sidecar daemon for `Skynet-Seed` (Trainer & Inference).

Protocol: stdin/stdout JSON-lines (UTF-8), zero TCP ports, zero console windows, 100% offline.
Launched strictly in-process under native `SkynetVSEngine.exe --role core` (`0` child `python.exe`).

Architecture (`SkynetSeedTransformerV1`, Stage 0/1, `SkynetVS-Own`, trained 100% from random scratch):
  - `RMSNorm` + `RoPE` + `Grouped-Query Attention (GQA)` + `SwiGLU` FFN + tied embeddings + `Dropout (0.08 in train, 0.0 in eval)`;
  - Default config: `vocab_size=8192` (100% backwards-compatible with `vocab_size=4096` checkpoints),
    `d_model=384, n_layers=6, n_heads=6, n_kv_heads=2, d_ff=1024, max_seq_len=320, dropout=0.08`;
  - Anti-Overfit Trainer: `label_smoothing=0.04` during backward pass, deterministic stratified `10% Validation Split`
    across all `<|intent|>` classes (`val_pairs` NEVER participate in `loss.backward()`), `val_loss` measured every `80`
    steps, and automatic `Val-Loss Auto-Stop` (`auto_stopped_overfit_guard=True`) when the textbook is mastered;
  - Anti-Stutter Decoder: `no_repeat_ngram_size=3` + consecutive bigram repeat blocker;
  - Innate Neuro-Symbolic Reflex `<|calc|>...<|/calc|>` (`ast.parse`, `0` `eval()`, digits + Russian number words)
    and dual-gender voice persona conditioning (`<|system|>голос:ж` / `<|system|>голос:м`);
  - Cold NVML Thermostat (`>= 58 °C` micro-pause cooling), `< 100 ms` instant batch pause, and `0.0 MiB VRAM` parking.
"""
from __future__ import annotations

import argparse
import ast
import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import gc
import hashlib
import io
import json
import math
import os
from pathlib import Path
import random
import re as _re
import sys
import threading
import time

# Force strictly offline execution before any ML imports.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["ORT_DISABLE_TELEMETRY"] = "1"


def _preparse_device(argv: list[str]) -> str:
    for i, tok in enumerate(argv):
        if tok == "--device" and i + 1 < len(argv):
            return str(argv[i + 1]).strip().lower()
        if tok.startswith("--device="):
            return tok.split("=", 1)[1].strip().lower()
    return "auto"


if _preparse_device(sys.argv[1:]) == "cpu":
    os.environ["CUDA_VISIBLE_DEVICES"] = ""


# Save original stdout FD for pure JSON-lines and route fd 1 -> stderr so native C++/CUDA logs never interleave.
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

    threading.Thread(target=_watch, name="seed-parent-watch", daemon=True).start()


# ---------------------------------------------------------------------------
# Win32 DXGI 1.4 / NVML Per-Process VRAM, GPU Temp (°C), and WorkingSet Trim
# ---------------------------------------------------------------------------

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


class _NvmlMonitor:
    """Persistent lightweight `nvml.dll` reader for GPU temperature (°C) and per-PID VRAM (< 0.1 ms)."""

    def __init__(self) -> None:
        self._nvml = None
        self._handle = ctypes.c_void_p(0)
        self._ready = False
        if os.name != "nt":
            return
        for cand in (
            "nvml.dll",
            r"C:\Windows\System32\nvml.dll",
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvml.dll",
        ):
            try:
                self._nvml = ctypes.WinDLL(cand)
                break
            except OSError:
                continue
        if self._nvml is None:
            return
        try:
            if int(self._nvml.nvmlInit_v2()) == 0:
                h = ctypes.c_void_p(0)
                if int(self._nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h))) == 0 and h.value:
                    self._handle = h
                    self._ready = True
        except Exception:
            self._ready = False

    def query_temp_c(self) -> float | None:
        if not self._ready or self._nvml is None:
            return None
        try:
            temp = ctypes.c_uint(0)
            if int(self._nvml.nvmlDeviceGetTemperature(self._handle, 0, ctypes.byref(temp))) == 0:
                val = float(temp.value)
                if 5.0 <= val <= 130.0:
                    return val
        except Exception:
            pass
        return None

    def query_own_vram_mib(self) -> float | None:
        if not self._ready or self._nvml is None:
            return None

        class _NvmlProcInfo(ctypes.Structure):
            _fields_ = [
                ("pid", ctypes.c_uint),
                ("usedGpuMemory", ctypes.c_ulonglong),
                ("gpuInstanceId", ctypes.c_uint),
                ("computeInstanceId", ctypes.c_uint),
            ]

        my_pid = os.getpid()
        max_plausible = 256 * 1024 * 1024 * 1024
        try:
            for fn_name in ("nvmlDeviceGetComputeRunningProcesses_v3", "nvmlDeviceGetGraphicsRunningProcesses_v3"):
                fn = getattr(self._nvml, fn_name, None)
                if fn is None:
                    continue
                count = ctypes.c_uint(64)
                arr = (_NvmlProcInfo * 64)()
                if int(fn(self._handle, ctypes.byref(count), arr)) == 0:
                    for i in range(min(int(count.value), 64)):
                        mem_b = int(arr[i].usedGpuMemory)
                        if int(arr[i].pid) == my_pid and 0 < mem_b < max_plausible:
                            return round(float(mem_b) / (1024.0 * 1024.0), 1)
        except Exception:
            pass
        return None

    def shutdown(self) -> None:
        if self._nvml is not None and self._ready:
            self._ready = False
            try:
                self._nvml.nvmlShutdown()
            except Exception:
                pass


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
    if os.name != "nt":
        return None
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.argtypes = ()
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        proc_h = k32.GetCurrentProcess()
        pmc = _PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        fn = getattr(k32, "K32GetProcessMemoryInfo", None)
        if fn is not None:
            fn.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESS_MEMORY_COUNTERS), wintypes.DWORD)
            fn.restype = wintypes.BOOL
            if bool(fn(proc_h, ctypes.byref(pmc), pmc.cb)):
                return round(float(pmc.WorkingSetSize) / (1024.0 * 1024.0), 1)
    except Exception:
        pass
    return None


def _trim_process_working_set_win32() -> bool:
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
        fn = getattr(k32, "K32EmptyWorkingSet", None)
        if fn is not None:
            fn.argtypes = (wintypes.HANDLE,)
            fn.restype = wintypes.BOOL
            return bool(fn(proc_h))
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Self-Contained Safe AST Neuro-Symbolic Arithmetic & Dual-Gender Morpho Adapter
# ---------------------------------------------------------------------------

CALC_OPEN_TOKEN = "<|calc|>"
CALC_CLOSE_TOKEN = "<|/calc|>"
_CALC_BLOCK_STRIP_RE = _re.compile(r"<\|calc\|>[\s\S]*?<\|/calc\|>")


@dataclass(frozen=True)
class _RuntimeMathCalc:
    ok: bool
    expr_str: str
    result_str: str
    russian_summary: str
    error: str = ""

    def format_calc_tag(self) -> str:
        if not self.ok:
            return f"{CALC_OPEN_TOKEN}{self.expr_str} = {self.error or 'error'}{CALC_CLOSE_TOKEN}"
        return f"{CALC_OPEN_TOKEN}{self.expr_str} = {self.result_str}{CALC_CLOSE_TOKEN}"


_RU_NUM_UNITS: dict[str, int] = {
    "ноль": 0, "нуль": 0, "нуля": 0, "ноля": 0, "нулю": 0,
    "один": 1, "одна": 1, "одно": 1, "одну": 1, "одного": 1, "одной": 1, "единица": 1, "единицы": 1,
    "два": 2, "две": 2, "двух": 2, "двум": 2, "двумя": 2,
    "три": 3, "трех": 3, "трёх": 3, "трем": 3, "трём": 3, "тремя": 3,
    "четыре": 4, "четырех": 4, "четырёх": 4, "четырем": 4, "четырём": 4, "четырьмя": 4,
    "пять": 5, "пяти": 5, "пятью": 5,
    "шесть": 6, "шести": 6, "шестью": 6,
    "семь": 7, "семи": 7, "семью": 7,
    "восемь": 8, "восьми": 8, "восемью": 8, "восьмью": 8,
    "девять": 9, "девяти": 9, "девятью": 9,
    "десять": 10, "десяти": 10, "десятью": 10,
    "одиннадцать": 11, "одиннадцати": 11,
    "двенадцать": 12, "двенадцати": 12,
    "тринадцать": 13, "тринадцати": 13,
    "четырнадцать": 14, "четырнадцати": 14,
    "пятнадцать": 15, "пятнадцати": 15,
    "шестнадцать": 16, "шестнадцати": 16,
    "семнадцать": 17, "семнадцати": 17,
    "восемнадцать": 18, "восемнадцати": 18,
    "девятнадцать": 19, "девятнадцати": 19,
}
_RU_NUM_TENS: dict[str, int] = {
    "двадцать": 20, "двадцати": 20, "двадцатью": 20,
    "тридцать": 30, "тридцати": 30, "тридцатью": 30,
    "сорок": 40, "сорока": 40,
    "пятьдесят": 50, "пятидесяти": 50, "пятьюдесятью": 50,
    "шестьдесят": 60, "шестидесяти": 60, "шестьюдесятью": 60,
    "семьдесят": 70, "семидесяти": 70, "семьюдесятью": 70,
    "восемьдесят": 80, "восьмидесяти": 80, "восемьюдесятью": 80,
    "девяносто": 90, "девяноста": 90,
}
_RU_NUM_HUNDREDS: dict[str, int] = {
    "сто": 100, "ста": 100,
    "двести": 200, "двухсот": 200, "двумстам": 200,
    "триста": 300, "трехсот": 300, "трёхсот": 300,
    "четыреста": 400, "четырехсот": 400, "четырёхсот": 400,
    "пятьсот": 500, "пятисот": 500,
    "шестьсот": 600, "шестисот": 600,
    "семьсот": 700, "семисот": 700,
    "восемьсот": 800, "восьмисот": 800,
    "девятьсот": 900, "девятисот": 900,
}
_RU_NUM_SCALES: dict[str, int] = {
    "тысяча": 1_000, "тысячи": 1_000, "тысячу": 1_000, "тысяч": 1_000, "тысячей": 1_000,
    "миллион": 1_000_000, "миллиона": 1_000_000, "миллионов": 1_000_000,
    "миллиард": 1_000_000_000, "миллиарда": 1_000_000_000, "миллиардов": 1_000_000_000,
}
_RU_ALL_NUM_WORDS: frozenset[str] = frozenset(
    {*_RU_NUM_UNITS, *_RU_NUM_TENS, *_RU_NUM_HUNDREDS, *_RU_NUM_SCALES, "полтора", "полторы"}
)
_NON_MATH_GUARD_RE = _re.compile(
    r"(?i)\b(?:"
    r"таймер\w*|будильник\w*|напомн\w*|запомн\w*|сохран\w+\s+в\s+памят\w*|запиш\w+\s+в\s+памят\w*|"
    r"громкост\w*|звук\w*|музык\w*|трек\w*|наушник\w*|колонк\w*|окн\w*|браузер\w*|блокнот\w*|"
    r"проводник\w*|телеграм\w*|терминал\w*|корзин\w*|скриншот\w*|запис\w+\s+экран\w*|"
    r"python|питон\w*|функци\w*|список|списка|кортеж\w*|словар\w*|массив\w*|переменн\w*|код\w*|скрипт\w*|"
    r"курс\w*|доллар\w*|евро|рубл\w*|биткоин\w*|погод\w*|новост\w*|чемпионат\w*|самолет\w*|самолёт\w*|"
    r"дней\s+в|часов\s+в|минут\s+в|секунд\s+в|месяцев\s+в|времен\w*\s+года|високосн\w*|"
    r"разрешени\w*|монитор\w*|видеокарт\w*|rtx|порт\w*|туннел\w*|шаг\w*\s+обучен\w*|чекпоинт\w*"
    r")\b"
)


def _parse_ru_words(words: list[str]) -> int | float | None:
    if not words:
        return None
    if len(words) == 1 and words[0] in ("полтора", "полторы"):
        return 1.5
    total = 0
    current: int | float = 0
    for w in words:
        if w in ("полтора", "полторы"):
            current += 1.5
        elif w in _RU_NUM_HUNDREDS:
            current += _RU_NUM_HUNDREDS[w]
        elif w in _RU_NUM_TENS:
            current += _RU_NUM_TENS[w]
        elif w in _RU_NUM_UNITS:
            current += _RU_NUM_UNITS[w]
        elif w in _RU_NUM_SCALES:
            mult = current if current > 0 else 1
            total += int(mult * _RU_NUM_SCALES[w])
            current = 0
        else:
            return None
    res = total + current
    return int(res) if isinstance(res, int) or float(res).is_integer() else float(res)


def _replace_ru_num_spans(text: str) -> str:
    parts = _re.findall(r"[А-Яа-яЁё]+|[^А-Яа-яЁё]+", text)
    out: list[str] = []
    i, n = 0, len(parts)
    while i < n:
        low = parts[i].lower().replace("ё", "е")
        if low in _RU_ALL_NUM_WORDS:
            seq = [low]
            j = i + 1
            while j + 1 < n and parts[j].strip() == "" and " " in parts[j]:
                nxt = parts[j + 1].lower().replace("ё", "е")
                if nxt in _RU_ALL_NUM_WORDS:
                    seq.append(nxt)
                    j += 2
                else:
                    break
            val = _parse_ru_words(seq)
            if val is not None:
                out.append(str(val))
                i = j
                continue
        out.append(parts[i])
        i += 1
    return "".join(out)


def _fmt_num(val: int | float) -> str:
    if isinstance(val, int):
        return str(val)
    r = round(val)
    if abs(val - r) < 1e-9:
        return str(int(r))
    s = f"{val:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class _DivZero(Exception):
    pass


class _PowLimit(Exception):
    pass


def _walk_ast_math(node: ast.AST) -> int | float:
    if isinstance(node, ast.Expression):
        return _walk_ast_math(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("bad_const")
        if abs(node.value) > 10 ** 18:
            raise _PowLimit()
        return node.value
    if isinstance(node, ast.UnaryOp):
        v = _walk_ast_math(node.operand)
        if isinstance(node.op, ast.UAdd):
            return +v
        if isinstance(node.op, ast.USub):
            return -v
        raise ValueError("bad_unary")
    if isinstance(node, ast.BinOp):
        a = _walk_ast_math(node.left)
        b = _walk_ast_math(node.right)
        op = node.op
        if isinstance(op, ast.Add):
            res: int | float = a + b
        elif isinstance(op, ast.Sub):
            res = a - b
        elif isinstance(op, ast.Mult):
            res = a * b
        elif isinstance(op, ast.Div):
            if b == 0:
                raise _DivZero()
            res = (a // b) if (isinstance(a, int) and isinstance(b, int) and a % b == 0) else (a / b)
        elif isinstance(op, ast.FloorDiv):
            if b == 0:
                raise _DivZero()
            res = a // b
        elif isinstance(op, ast.Mod):
            if b == 0:
                raise _DivZero()
            res = a % b
        elif isinstance(op, ast.Pow):
            if abs(b) > 20 or abs(a) > 1_000_000:
                raise _PowLimit()
            if a == 0 and b < 0:
                raise _DivZero()
            res = a ** b
        else:
            raise ValueError("bad_binop")
        if not math.isfinite(float(res)) or abs(res) > 10 ** 18:
            raise _PowLimit()
        return res
    raise ValueError("forbidden_ast")


def _safe_eval_expr(expr: str) -> _RuntimeMathCalc:
    clean = " ".join(str(expr or "").strip().split())
    if not clean or len(clean) > 160 or not _re.fullmatch(r"[0-9+\-*/().%\s]+", clean):
        return _RuntimeMathCalc(False, clean, "", "", error="invalid")
    try:
        tree = ast.parse(clean, mode="eval")
    except SyntaxError:
        return _RuntimeMathCalc(False, clean, "", "", error="syntax")
    nodes = list(ast.walk(tree))
    if len(nodes) > 36 or not any(isinstance(nd, ast.BinOp) for nd in nodes):
        return _RuntimeMathCalc(False, clean, "", "", error="no_op")
    try:
        val = _walk_ast_math(tree)
        rs = _fmt_num(val)
        pretty = clean.replace("**", "^").replace("*", "×")
        return _RuntimeMathCalc(True, clean, rs, f"Результат вычисления {pretty} равен {rs}.")
    except _DivZero:
        return _RuntimeMathCalc(False, clean, "", "На ноль делить нельзя.", error="division_by_zero")
    except _PowLimit:
        return _RuntimeMathCalc(False, clean, "", "Степень слишком велика для безопасного точного вычисления.", error="power_overflow_guard")
    except Exception:
        return _RuntimeMathCalc(False, clean, "", "", error="eval_err")


_NUM_P = r"-?\d+(?:\.\d+)?"


def _solve_neuro_symbolic_math_ru(user_text: str) -> _RuntimeMathCalc | None:
    raw = " ".join(str(user_text or "").strip().split())
    if not raw or len(raw) > 320 or _NON_MATH_GUARD_RE.search(raw):
        return None
    norm = _replace_ru_num_spans(_re.sub(r"(?<=\d),(?=\d)", ".", raw))
    low = norm.lower().replace("ё", "е").strip(" ?!.,;—–")

    m_pct = _re.search(rf"(?:^|\b)({_NUM_P})\s*(?:%|процент\w*)\s+от\s+(?:числа\s+)?({_NUM_P})(?:\b|$)", low)
    if m_pct:
        p_s, n_s = m_pct.group(1), m_pct.group(2)
        res = _safe_eval_expr(f"({p_s} * {n_s}) / 100")
        if res.ok:
            return _RuntimeMathCalc(True, res.expr_str, res.result_str, f"{p_s}% от {n_s} равно {res.result_str}.")

    m_sq = _re.search(rf"(?:\bквадрат\s+(?:числа\s+)?({_NUM_P})\b|\b({_NUM_P})\s+в\s+квадрате\b)", low)
    if m_sq:
        n_s = m_sq.group(1) or m_sq.group(2)
        res = _safe_eval_expr(f"{n_s} ** 2")
        if res.ok:
            return _RuntimeMathCalc(True, res.expr_str, res.result_str, f"Квадрат числа {n_s} равен {res.result_str} ({n_s} × {n_s} = {res.result_str}).")

    m_cb = _re.search(rf"(?:\bкуб\s+(?:числа\s+)?({_NUM_P})\b|\b({_NUM_P})\s+в\s+кубе\b)", low)
    if m_cb:
        n_s = m_cb.group(1) or m_cb.group(2)
        res = _safe_eval_expr(f"{n_s} ** 3")
        if res.ok:
            return _RuntimeMathCalc(True, res.expr_str, res.result_str, f"Куб числа {n_s} равен {res.result_str}.")

    m_rt = _re.search(rf"\b(?:квадратный\s+)?корень\s+из\s+(?:числа\s+)?({_NUM_P})\b", low)
    if m_rt:
        n_s = m_rt.group(1)
        vf = float(n_s)
        if vf < 0:
            return _RuntimeMathCalc(False, f"sqrt({n_s})", "", "Квадратный корень из отрицательного числа в действительных числах не определён.", error="negative_sqrt")
        rs = _fmt_num(math.sqrt(vf))
        return _RuntimeMathCalc(True, f"sqrt({n_s})", rs, f"Квадратный корень из {n_s} равен {rs}.")

    m_div_v = _re.search(rf"\b(?:раздели(?:ть)?|подели(?:ть)?)\s+({_NUM_P})\s+на\s+({_NUM_P})\b", low)
    if m_div_v:
        a_s, b_s = m_div_v.group(1), m_div_v.group(2)
        res = _safe_eval_expr(f"{a_s} / {b_s}")
        if res.ok:
            return _RuntimeMathCalc(True, res.expr_str, res.result_str, f"{a_s} разделить на {b_s} равно {res.result_str} ({a_s} / {b_s} = {res.result_str}).")
        if res.error == "division_by_zero":
            return res

    m_mul_v = _re.search(rf"\b(?:умножь(?:те)?|помножь(?:те)?)\s+({_NUM_P})\s+на\s+({_NUM_P})\b", low)
    if m_mul_v:
        a_s, b_s = m_mul_v.group(1), m_mul_v.group(2)
        res = _safe_eval_expr(f"{a_s} * {b_s}")
        if res.ok:
            return _RuntimeMathCalc(True, res.expr_str, res.result_str, f"Произведение {a_s} и {b_s} равно {res.result_str} ({a_s} × {b_s} = {res.result_str}).")

    m_sub_from = _re.search(rf"\b(?:из|от)\s+({_NUM_P})\s+(?:вычти|вычесть|отними|отнять)\s+({_NUM_P})\b", low)
    if m_sub_from:
        a_s, b_s = m_sub_from.group(1), m_sub_from.group(2)
        res = _safe_eval_expr(f"{a_s} - {b_s}")
        if res.ok:
            return _RuntimeMathCalc(True, res.expr_str, res.result_str, f"Разность {a_s} и {b_s} равна {res.result_str} ({a_s} − {b_s} = {res.result_str}).")

    m_add_to = _re.search(rf"\b(?:к\s+({_NUM_P})\s+прибав(?:ь|ить)\s+({_NUM_P})|сложи(?:ть)?\s+({_NUM_P})\s+и\s+({_NUM_P}))\b", low)
    if m_add_to:
        a_s = m_add_to.group(1) or m_add_to.group(3)
        b_s = m_add_to.group(2) or m_add_to.group(4)
        res = _safe_eval_expr(f"{a_s} + {b_s}")
        if res.ok:
            return _RuntimeMathCalc(True, res.expr_str, res.result_str, f"Сумма {a_s} и {b_s} равна {res.result_str} ({a_s} + {b_s} = {res.result_str}).")

    s_expr = low
    s_expr = _re.sub(r"\b(?:умножить|помножить|умноженное)\s+на\b", " * ", s_expr)
    s_expr = _re.sub(r"\b(?:разделить|поделить|деленное)\s+на\b", " / ", s_expr)
    s_expr = _re.sub(r"\b(?:в\s+степени)\b", " ** ", s_expr)
    s_expr = _re.sub(r"\b(?:плюс|прибавить)\b", " + ", s_expr)
    s_expr = _re.sub(r"\b(?:минус|вычесть|отнять)\b", " - ", s_expr)
    s_expr = s_expr.replace("×", " * ").replace("·", " * ").replace("÷", " / ").replace("−", " - ").replace("–", " - ")
    s_expr = _re.sub(r"(?<=\d)\s*:\s*(?=-?\d)", " / ", s_expr)
    s_expr = _re.sub(r"\^", " ** ", s_expr)

    for m_cand in _re.finditer(r"[\d(][\d+\-*/().\s]*[\d)]", s_expr):
        span = " ".join(m_cand.group(0).strip().split())
        if not _re.search(r"(?:\*\*|[+\-*/])", span):
            continue
        res = _safe_eval_expr(span)
        if res.ok or res.error in ("division_by_zero", "power_overflow_guard"):
            m_bin = _re.fullmatch(rf"({_NUM_P})\s*(\+|-|\*|/|\*\*)\s*({_NUM_P})", span)
            if res.ok and m_bin:
                lhs, op_sym, rhs = m_bin.group(1), m_bin.group(2), m_bin.group(3)
                if op_sym == "+":
                    summary = f"Сумма {lhs} и {rhs} равна {res.result_str} ({lhs} + {rhs} = {res.result_str})."
                elif op_sym == "-":
                    summary = f"Разность {lhs} и {rhs} равна {res.result_str} ({lhs} − {rhs} = {res.result_str})."
                elif op_sym == "*":
                    summary = f"Произведение {lhs} и {rhs} равно {res.result_str} ({lhs} × {rhs} = {res.result_str})."
                elif op_sym == "/":
                    summary = f"{lhs} разделить на {rhs} равно {res.result_str} ({lhs} / {rhs} = {res.result_str})."
                else:
                    summary = f"{lhs} в степени {rhs} равно {res.result_str}."
                return _RuntimeMathCalc(True, span, res.result_str, summary)
            return res
    return None


_DAEMON_FEM_TO_MASC: dict[str, str] = {
    "готова": "готов", "рада": "рад", "должна": "должен", "уверена": "уверен",
    "согласна": "согласен", "способна": "способен", "обязана": "обязан",
    "провела": "провёл", "нашла": "нашёл", "проверила": "проверил", "выполнила": "выполнил",
    "сделала": "сделал", "подготовила": "подготовил", "обновила": "обновил",
    "сохранила": "сохранил", "запомнила": "запомнил", "забыла": "забыл",
    "удалила": "удалил", "восстановила": "восстановил", "поняла": "понял",
    "услышала": "услышал", "увидела": "увидел", "заметила": "заметил",
    "изучила": "изучил", "ответила": "ответил", "написала": "написал",
    "сказала": "сказал", "объяснила": "объяснил", "уточнила": "уточнил",
    "помогла": "помог", "смогла": "смог", "могла": "мог", "освоила": "освоил",
    "попробовала": "попробовал", "постаралась": "постарался", "ошиблась": "ошибся",
    "разобралась": "разобрался", "убедилась": "убедился", "убеждена": "убеждён",
    "сосредоточена": "сосредоточен", "свободна": "свободен", "внимательна": "внимателен",
    "привыкла": "привык", "стала": "стал", "была": "был", "знала": "знал",
    "думала": "думал", "хотела": "хотел", "решила": "решил", "создала": "создал",
    "посчитала": "посчитал", "подсчитала": "подсчитал",
}
_DAEMON_ADV_RE = (
    r"(?:уже|только\s+что|всегда|сразу|также|тоже|внимательно|сейчас|быстро|"
    r"снова|пока|не|ещё|еще|очень|лично|успешно|аккуратно|полностью|твёрдо|твердо|искренне)"
)
_DAEMON_FEM_ALT = "|".join(sorted(_DAEMON_FEM_TO_MASC.keys(), key=len, reverse=True))
_DAEMON_YA_FEM_RE = _re.compile(
    rf"(?i)(?<![А-Яа-яЁёA-Za-z0-9_])(я(?:\s+{_DAEMON_ADV_RE}){{0,2}}\s+)({_DAEMON_FEM_ALT})(?![А-Яа-яЁёA-Za-z0-9_])"
)
_DAEMON_COMPOUND_YA_FEM_RE = _re.compile(
    rf"(?i)(?<![А-Яа-яЁёA-Za-z0-9_])(я\b[^.!?;\n]{{0,95}}?\s+(?:и|а\s+также|да)\s+(?:{_DAEMON_ADV_RE}\s+){{0,2}})({_DAEMON_FEM_ALT})(?![А-Яа-яЁёA-Za-z0-9_])"
)
_DAEMON_START_FEM_RE = _re.compile(
    r"(?i)(^|(?:[.!?…\n—–:;(]\s+)|(?:всегда|буду|очень|тоже|полностью)\s+)(готова|рада|согласна|поняла\s+вас)(?=[!.,;\s]|$)"
)


def _match_case_daemon(src: str, repl_low: str) -> str:
    if not src:
        return repl_low
    if src[0].isupper():
        return repl_low[0].upper() + repl_low[1:]
    return repl_low


def _adapt_fem_to_masc_ru(text: str) -> str:
    def _start_sub(m: _re.Match[str]) -> str:
        w = m.group(2).lower()
        rep = "понял вас" if w.startswith("поняла") else _DAEMON_FEM_TO_MASC.get(w, w)
        return m.group(1) + _match_case_daemon(m.group(2), rep)

    out = _DAEMON_START_FEM_RE.sub(_start_sub, text)
    out = _DAEMON_YA_FEM_RE.sub(
        lambda m: m.group(1) + _match_case_daemon(m.group(2), _DAEMON_FEM_TO_MASC[m.group(2).lower()]),
        out,
    )
    out = _DAEMON_COMPOUND_YA_FEM_RE.sub(
        lambda m: m.group(1) + _match_case_daemon(m.group(2), _DAEMON_FEM_TO_MASC[m.group(2).lower()]),
        out,
    )
    out = _re.sub(
        r"(?i)\bваша\s+локальная\s+(?:интеллектуальная\s+)?помощница\b",
        lambda m: _match_case_daemon(
            m.group(0),
            "ваш локальный интеллектуальный помощник" if "интеллектуальн" in m.group(0).lower() else "ваш локальный помощник",
        ),
        out,
    )
    out = _re.sub(
        r"(?i)\bлокальная\s+(?:интеллектуальная\s+)?помощница\b",
        lambda m: _match_case_daemon(
            m.group(0),
            "локальный интеллектуальный помощник" if "интеллектуальн" in m.group(0).lower() else "локальный помощник",
        ),
        out,
    )
    return out


_DAEMON_CODE_SPAN_SPLIT_RE = _re.compile(r"(```[\s\S]*?```|`[^`\n]+`)")


def _fix_orphan_guillemets_segment(seg: str) -> str:
    if "«" not in seg and "»" not in seg:
        return seg
    chars: list[str] = []
    open_positions: list[int] = []
    for ch in seg:
        if ch == "«":
            open_positions.append(len(chars))
            chars.append(ch)
        elif ch == "»":
            if open_positions:
                open_positions.pop()
                chars.append(ch)
            # else: drop orphan closing `»`
        else:
            chars.append(ch)
    # Drop any unmatched trailing opening `«` (e.g. `... «` or `... «.`)
    if open_positions:
        for pos in reversed(open_positions):
            tail_after = "".join(chars[pos + 1 :]).strip()
            if not tail_after or all(c in ".?!,;:-—–… " for c in tail_after) or len(open_positions) == 1:
                chars[pos] = ""
    out = "".join(chars)
    out = _re.sub(r"[ \t]{2,}", " ", out)
    out = _re.sub(r"\s+([.,!?;:])", r"\1", out)
    return out.strip()


def _fix_orphan_guillemets(text: str) -> str:
    if not text or ("«" not in text and "»" not in text):
        return text
    parts = _DAEMON_CODE_SPAN_SPLIT_RE.split(text)
    if len(parts) == 1:
        return _fix_orphan_guillemets_segment(text)
    rebuilt = [
        p if (p.startswith("`")) else _fix_orphan_guillemets_segment(p)
        for p in parts
    ]
    return "".join(rebuilt).strip()


def _decline_ru_unit(n: int, unit_kind: str) -> str:
    n_abs = abs(int(n))
    m100 = n_abs % 100
    m10 = n_abs % 10
    if unit_kind == "sec":
        if 11 <= m100 <= 14:
            return "секунд"
        if m10 == 1:
            return "секунду"
        if 2 <= m10 <= 4:
            return "секунды"
        return "секунд"
    if unit_kind == "min":
        if 11 <= m100 <= 14:
            return "минут"
        if m10 == 1:
            return "минуту"
        if 2 <= m10 <= 4:
            return "минуты"
        return "минут"
    if unit_kind == "hour":
        if 11 <= m100 <= 14:
            return "часов"
        if m10 == 1:
            return "час"
        if 2 <= m10 <= 4:
            return "часа"
        return "часов"
    if unit_kind == "pct":
        if 11 <= m100 <= 14:
            return "процентов"
        if m10 == 1:
            return "процент"
        if 2 <= m10 <= 4:
            return "процента"
        return "процентов"
    return ""


def _extract_prompt_timer_slot(clean_prompt: str) -> tuple[int, str] | None:
    norm = _replace_ru_num_spans(clean_prompt).lower().replace("ё", "е")
    m = _re.search(r"(?<![:\d])\b(\d{1,4})\s*(секунд\w*|сек\b|минут\w*|мин\b|час\w*)\b", norm)
    if m:
        val = int(m.group(1))
        u_raw = m.group(2)
        if u_raw.startswith("сек"):
            return (val, "sec")
        if u_raw.startswith("мин"):
            return (val, "min")
        if u_raw.startswith("час"):
            return (val, "hour")
    if _re.search(r"\bполтора\s+часа\b", norm):
        return (90, "min")
    if _re.search(r"\bполчаса\b", norm):
        return (30, "min")
    return None


def _extract_prompt_volume_pct(clean_prompt: str) -> int | None:
    norm = _replace_ru_num_spans(clean_prompt).lower().replace("ё", "е")
    m = _re.search(r"\b(\d{1,3})\s*(?:%|процент\w*)", norm)
    if m:
        val = int(m.group(1))
        if 0 <= val <= 100:
            return val
    return None


def _has_action_hint_numeric_slot(clean_prompt: str) -> bool:
    low = clean_prompt.lower().replace("ё", "е")
    if any(k in low for k in ("таймер", "засек", "будильн", "напомн", "минут", "секунд", "час")):
        if _extract_prompt_timer_slot(clean_prompt) is not None:
            return True
    if any(k in low for k in ("громкост", "звук", "процент", "%")):
        if _extract_prompt_volume_pct(clean_prompt) is not None:
            return True
    return False


def _sync_action_hint_numeric_slots(clean_prompt: str, pred_intent: str, final_text: str) -> str:
    if not final_text or "«" not in final_text or "»" not in final_text:
        return final_text

    if pred_intent == "action_hint.timer_reminder":
        slot = _extract_prompt_timer_slot(clean_prompt)
        if slot is None:
            return final_text
        req_n, unit_kind = slot
        target_phrase = f"{req_n} {_decline_ru_unit(req_n, unit_kind)}"

        def _repl_timer_quote(mq: _re.Match[str]) -> str:
            inner = mq.group(1)
            if "скайнет" not in inner.lower():
                return mq.group(0)
            m_dur = _re.search(r"\b(\d{1,4})\s*(секунд\w*|минут\w*|час\w*)\b", inner, flags=_re.IGNORECASE)
            if m_dur:
                cur_n = int(m_dur.group(1))
                cur_u_raw = m_dur.group(2).lower()
                cur_kind = "sec" if cur_u_raw.startswith("сек") else ("min" if cur_u_raw.startswith("мин") else "hour")
                if cur_n != req_n or cur_kind != unit_kind:
                    fixed_inner = inner[: m_dur.start()] + target_phrase + inner[m_dur.end() :]
                    return f"«{fixed_inner}»"
            elif _re.search(r"(?i)\b(?:таймер|засек|постав)", clean_prompt) and not _re.search(
                r"(?i)\b(?:отмен|останов|сколько\s+осталось|напомн)", clean_prompt
            ):
                return f"«Скайнет, поставь таймер на {target_phrase}»"
            return mq.group(0)

        return _re.sub(r"«([^»]+)»", _repl_timer_quote, final_text)

    if pred_intent == "action_hint.media_volume":
        req_pct = _extract_prompt_volume_pct(clean_prompt)
        if req_pct is None:
            return final_text
        target_phrase = f"{req_pct} {_decline_ru_unit(req_pct, 'pct')}"

        def _repl_vol_quote(mq: _re.Match[str]) -> str:
            inner = mq.group(1)
            if "скайнет" not in inner.lower():
                return mq.group(0)
            m_pct = _re.search(r"\b(\d{1,3})\s*(?:%|процент\w*)", inner, flags=_re.IGNORECASE)
            if m_pct:
                if int(m_pct.group(1)) != req_pct:
                    fixed_inner = inner[: m_pct.start()] + target_phrase + inner[m_pct.end() :]
                    return f"«{fixed_inner}»"
                return mq.group(0)
            if _re.search(r"(?i)\b(?:громкост|звук|потише|погромче|убав|прибав)", inner):
                return f"«Скайнет, громкость {target_phrase}»"
            return mq.group(0)

        return _re.sub(r"«([^»]+)»", _repl_vol_quote, final_text)

    return final_text


# ---------------------------------------------------------------------------
# Self-Contained BPE Runtime Loader (100% compatible with `tokenizer.json` in EXE)
# ---------------------------------------------------------------------------

PAD_ID = 0
BOS_ID = 1
EOS_ID = 2
SYSTEM_ID = 3
USER_ID = 4
INTENT_OPEN_ID = 5
INTENT_CLOSE_ID = 6
ASSISTANT_ID = 7
CODE_OPEN_ID = 8
CODE_CLOSE_ID = 9
BYTE_TOKEN_OFFSET = 10

SPECIAL_TOKENS_V1: tuple[str, ...] = (
    "<|pad|>",
    "<|bos|>",
    "<|eos|>",
    "<|system|>",
    "<|user|>",
    "<|intent|>",
    "<|/intent|>",
    "<|assistant|>",
    "<|code|>",
    "<|/code|>",
)
SPECIAL_TOKEN_TO_ID = {tok: idx for idx, tok in enumerate(SPECIAL_TOKENS_V1)}
ID_TO_SPECIAL_TOKEN = {idx: tok for idx, tok in enumerate(SPECIAL_TOKENS_V1)}
_SPECIAL_SPLIT_RE = _re.compile("(" + "|".join(_re.escape(t) for t in SPECIAL_TOKENS_V1) + ")")
_PRETOKENIZE_RE = _re.compile(r"<\|/?calc\|>| ?[А-Яа-яЁёA-Za-z]+| ?[0-9]{1,3}| ?[^\sА-Яа-яЁёA-Za-z0-9]+|\s+")


class _RuntimeBpeTokenizer:
    """Self-contained runtime reader for `SkynetSeedTokenizerV1` `tokenizer.json` (`4096` & `8192+`)."""

    def __init__(self, doc: dict) -> None:
        self.vocab_size = int(doc.get("vocab_size") or 4096)
        token_bytes: list[bytes] = [b""] * BYTE_TOKEN_OFFSET + [bytes([b]) for b in range(256)]
        merge_ranks: dict[tuple[int, int], tuple[int, int]] = {}
        for rank, pair in enumerate(doc.get("merges") or ()):
            a, b = int(pair[0]), int(pair[1])
            new_id = len(token_bytes)
            token_bytes.append(token_bytes[a] + token_bytes[b])
            merge_ranks[(a, b)] = (rank, new_id)
        self._token_bytes = tuple(token_bytes)
        self._merge_ranks = merge_ranks
        self._cache: dict[bytes, tuple[int, ...]] = {}

    @classmethod
    def load(cls, path: Path) -> "_RuntimeBpeTokenizer":
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def _encode_chunk(self, raw_b: bytes) -> tuple[int, ...]:
        if not raw_b:
            return ()
        if len(raw_b) == 1:
            return (raw_b[0] + BYTE_TOKEN_OFFSET,)
        hit = self._cache.get(raw_b)
        if hit is not None:
            return hit
        ids = [b + BYTE_TOKEN_OFFSET for b in raw_b]
        ranks = self._merge_ranks
        while len(ids) >= 2:
            best_rank = 1_000_000_000
            best_pair = None
            best_id = -1
            for i in range(len(ids) - 1):
                info = ranks.get((ids[i], ids[i + 1]))
                if info is not None and info[0] < best_rank:
                    best_rank, best_id = info
                    best_pair = (ids[i], ids[i + 1])
            if best_pair is None:
                break
            pa, pb = best_pair
            merged: list[int] = []
            i = 0
            n = len(ids)
            while i < n:
                if i + 1 < n and ids[i] == pa and ids[i + 1] == pb:
                    merged.append(best_id)
                    i += 2
                else:
                    merged.append(ids[i])
                    i += 1
            ids = merged
        out = tuple(ids)
        if len(self._cache) >= 8192:
            self._cache.clear()
        self._cache[raw_b] = out
        return out

    def encode(self, text: str) -> list[int]:
        out: list[int] = []
        for seg in _SPECIAL_SPLIT_RE.split(str(text or "")):
            if not seg:
                continue
            sp = SPECIAL_TOKEN_TO_ID.get(seg)
            if sp is not None:
                out.append(sp)
            else:
                for piece in _PRETOKENIZE_RE.findall(seg):
                    out.extend(self._encode_chunk(piece.encode("utf-8")))
        return out

    def token_to_bytes(self, tid: int) -> bytes:
        t = int(tid)
        if 0 <= t < BYTE_TOKEN_OFFSET:
            return ID_TO_SPECIAL_TOKEN[t].encode("utf-8")
        if BYTE_TOKEN_OFFSET <= t < len(self._token_bytes):
            return self._token_bytes[t]
        return bytes([32 + (t % 95)])


class _SeedStreamFilter:
    """Separates `<|intent|>...<|/intent|><|assistant|>` and `<|calc|>` from clean UTF-8 visible answer deltas."""

    def __init__(self, tok: _RuntimeBpeTokenizer) -> None:
        self.tok = tok
        self._in_intent = True
        self._saw_assistant = False
        self._intent_buf = bytearray()
        self._vis_buf = bytearray()
        self.predicted_intent: str = ""
        self._emitted_any = False
        self._calc_hold: str = ""

    @staticmethod
    def _pop_utf8(buf: bytearray) -> str:
        if not buf:
            return ""
        n = len(buf)
        hold = 0
        for back in range(1, min(4, n) + 1):
            b = buf[n - back]
            if (b & 0x80) == 0:
                hold = 0
                break
            if (b & 0xC0) == 0xC0:
                need = 2 if (b & 0xE0) == 0xC0 else (3 if (b & 0xF0) == 0xE0 else (4 if (b & 0xF8) == 0xF0 else 1))
                hold = back if back < need else 0
                break
        emit_n = n - hold
        if emit_n <= 0:
            return ""
        s = bytes(buf[:emit_n]).decode("utf-8", errors="replace")
        del buf[:emit_n]
        return s

    def _strip_calc_stream(self, chunk: str, *, final: bool = False) -> str:
        if not chunk and not self._calc_hold:
            return ""
        buf = self._calc_hold + chunk
        self._calc_hold = ""
        buf = _CALC_BLOCK_STRIP_RE.sub("", buf)
        if not final:
            oi = buf.find(CALC_OPEN_TOKEN)
            if oi >= 0:
                emit = buf[:oi]
                self._calc_hold = buf[oi:]
                if len(self._calc_hold) > 160:
                    emit += self._calc_hold.replace(CALC_OPEN_TOKEN, "").replace(CALC_CLOSE_TOKEN, "")
                    self._calc_hold = ""
                return emit
            for tag in (CALC_OPEN_TOKEN, CALC_CLOSE_TOKEN):
                for plen in range(len(tag) - 1, 1, -1):
                    if buf.endswith(tag[:plen]):
                        self._calc_hold = buf[-plen:]
                        return buf[:-plen]
        return buf.replace(CALC_OPEN_TOKEN, "").replace(CALC_CLOSE_TOKEN, "")

    def feed(self, tid: int) -> tuple[str | None, str]:
        t = int(tid)
        if t in (PAD_ID, BOS_ID, EOS_ID, SYSTEM_ID, USER_ID):
            return (None, "")
        if t == INTENT_OPEN_ID:
            if not self._saw_assistant and not self.predicted_intent:
                self._in_intent = True
            return (None, "")
        if t == INTENT_CLOSE_ID:
            if self._in_intent:
                self._in_intent = False
                self.predicted_intent = bytes(self._intent_buf).decode("utf-8", errors="replace").strip()
                self._intent_buf.clear()
                return (self.predicted_intent, "")
            return (None, "")
        if t == ASSISTANT_ID:
            if self._in_intent:
                self._in_intent = False
                raw_it = bytes(self._intent_buf).decode("utf-8", errors="replace").strip()
                self._intent_buf.clear()
                if raw_it and not self.predicted_intent:
                    self.predicted_intent = raw_it
                    self._saw_assistant = True
                    return (raw_it, "")
            self._saw_assistant = True
            return (None, "")
        if t == CODE_OPEN_ID:
            self._vis_buf.extend(b"\n```python\n")
            return (None, self._strip_calc_stream(self._pop_utf8(self._vis_buf)))
        if t == CODE_CLOSE_ID:
            self._vis_buf.extend(b"\n```\n")
            return (None, self._strip_calc_stream(self._pop_utf8(self._vis_buf)))

        rb = self.tok.token_to_bytes(t)
        if self._in_intent:
            self._intent_buf.extend(rb)
            if len(self._intent_buf) > 64:
                self._in_intent = False
                self._vis_buf.extend(self._intent_buf)
                self._intent_buf.clear()
                return (None, self._strip_calc_stream(self._pop_utf8(self._vis_buf)))
            return (None, "")

        self._vis_buf.extend(rb)
        d = self._strip_calc_stream(self._pop_utf8(self._vis_buf))
        if not self._emitted_any and d:
            d = d.lstrip()
            if d:
                self._emitted_any = True
        return (None, d)

    def flush(self) -> str:
        if self._in_intent and self._intent_buf:
            self._vis_buf.extend(self._intent_buf)
            self._intent_buf.clear()
            self._in_intent = False
        rem_utf8 = ""
        if self._vis_buf:
            rem_utf8 = bytes(self._vis_buf).decode("utf-8", errors="replace")
            self._vis_buf.clear()
        rem = self._strip_calc_stream(rem_utf8, final=True)
        if not rem:
            return ""
        return rem.lstrip() if not self._emitted_any else rem


# ---------------------------------------------------------------------------
# Pure PyTorch `SkynetSeedTransformerV1` (RMSNorm + RoPE + GQA + SwiGLU + Dropout)
# ---------------------------------------------------------------------------

import torch
import torch.nn as nn
import torch.nn.functional as F

THERMOSTAT_THRESHOLD_C = 58.0
LABEL_SMOOTHING_TRAIN = 0.04
VAL_SPLIT_RATIO = 0.10
VAL_CHECK_INTERVAL_STEPS = 80


@dataclass
class SeedModelConfig:
    vocab_size: int = 8192
    d_model: int = 384
    n_layers: int = 6
    n_heads: int = 6
    n_kv_heads: int = 2
    d_ff: int = 1024
    max_seq_len: int = 320
    rope_theta: float = 10000.0
    norm_eps: float = 1e-6
    tie_word_embeddings: bool = True
    dropout: float = 0.08


class RMSNorm(nn.Module):
    def __init__(self, dim: int, eps: float = 1e-6) -> None:
        super().__init__()
        self.eps = float(eps)
        self.weight = nn.Parameter(torch.ones(dim))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x_f32 = x.float()
        normed = x_f32 * torch.rsqrt(x_f32.pow(2).mean(-1, keepdim=True) + self.eps)
        return normed.to(dtype=x.dtype) * self.weight


def _build_rope_cache(max_seq_len: int, head_dim: int, theta: float, device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
    inv_freq = 1.0 / (theta ** (torch.arange(0, head_dim, 2, device=device, dtype=torch.float32) / float(head_dim)))
    positions = torch.arange(max_seq_len, device=device, dtype=torch.float32)
    freqs = torch.outer(positions, inv_freq)
    emb = torch.cat((freqs, freqs), dim=-1)
    return (emb.cos(), emb.sin())


def _apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    half = x.shape[-1] // 2
    x1 = x[..., :half]
    x2 = x[..., half:]
    rotated = torch.cat((-x2, x1), dim=-1)
    c = cos.unsqueeze(0).unsqueeze(0).to(dtype=x.dtype)
    s = sin.unsqueeze(0).unsqueeze(0).to(dtype=x.dtype)
    return (x * c) + (rotated * s)


class GroupedQueryAttention(nn.Module):
    def __init__(self, cfg: SeedModelConfig) -> None:
        super().__init__()
        assert cfg.d_model % cfg.n_heads == 0
        assert cfg.n_heads % cfg.n_kv_heads == 0
        self.n_heads = cfg.n_heads
        self.n_kv_heads = cfg.n_kv_heads
        self.n_rep = cfg.n_heads // cfg.n_kv_heads
        self.head_dim = cfg.d_model // cfg.n_heads
        self.dropout = max(0.0, float(cfg.dropout))
        self.wq = nn.Linear(cfg.d_model, self.n_heads * self.head_dim, bias=False)
        self.wk = nn.Linear(cfg.d_model, self.n_kv_heads * self.head_dim, bias=False)
        self.wv = nn.Linear(cfg.d_model, self.n_kv_heads * self.head_dim, bias=False)
        self.wo = nn.Linear(self.n_heads * self.head_dim, cfg.d_model, bias=False)

    def forward(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        past_kv: tuple[torch.Tensor, torch.Tensor] | None = None,
        use_cache: bool = False,
    ) -> tuple[torch.Tensor, tuple[torch.Tensor, torch.Tensor] | None]:
        bsz, seq_len, _ = x.shape
        q = self.wq(x).view(bsz, seq_len, self.n_heads, self.head_dim).transpose(1, 2)
        k = self.wk(x).view(bsz, seq_len, self.n_kv_heads, self.head_dim).transpose(1, 2)
        v = self.wv(x).view(bsz, seq_len, self.n_kv_heads, self.head_dim).transpose(1, 2)

        q = _apply_rope(q, cos, sin)
        k = _apply_rope(k, cos, sin)

        if past_kv is not None:
            k = torch.cat((past_kv[0], k), dim=2)
            v = torch.cat((past_kv[1], v), dim=2)
        next_kv = (k, v) if use_cache else None

        if self.n_rep > 1:
            k_attn = k.repeat_interleave(self.n_rep, dim=1)
            v_attn = v.repeat_interleave(self.n_rep, dim=1)
        else:
            k_attn = k
            v_attn = v

        is_causal = (past_kv is None) and (seq_len > 1)
        attn_drop = self.dropout if (self.training and past_kv is None and self.dropout > 0.0) else 0.0
        out = F.scaled_dot_product_attention(q, k_attn, v_attn, dropout_p=attn_drop, is_causal=is_causal)
        out = out.transpose(1, 2).contiguous().view(bsz, seq_len, self.n_heads * self.head_dim)
        proj = self.wo(out)
        if self.training and self.dropout > 0.0:
            proj = F.dropout(proj, p=self.dropout, training=True)
        return (proj, next_kv)


class SwiGLUFFN(nn.Module):
    def __init__(self, cfg: SeedModelConfig) -> None:
        super().__init__()
        self.dropout = max(0.0, float(cfg.dropout))
        self.w_gate = nn.Linear(cfg.d_model, cfg.d_ff, bias=False)
        self.w_up = nn.Linear(cfg.d_model, cfg.d_ff, bias=False)
        self.w_down = nn.Linear(cfg.d_ff, cfg.d_model, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = self.w_down(F.silu(self.w_gate(x)) * self.w_up(x))
        if self.training and self.dropout > 0.0:
            out = F.dropout(out, p=self.dropout, training=True)
        return out


class SeedDecoderBlock(nn.Module):
    def __init__(self, cfg: SeedModelConfig) -> None:
        super().__init__()
        self.attn_norm = RMSNorm(cfg.d_model, eps=cfg.norm_eps)
        self.attn = GroupedQueryAttention(cfg)
        self.ffn_norm = RMSNorm(cfg.d_model, eps=cfg.norm_eps)
        self.ffn = SwiGLUFFN(cfg)

    def forward(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        past_kv: tuple[torch.Tensor, torch.Tensor] | None = None,
        use_cache: bool = False,
    ) -> tuple[torch.Tensor, tuple[torch.Tensor, torch.Tensor] | None]:
        attn_out, next_kv = self.attn(self.attn_norm(x), cos, sin, past_kv=past_kv, use_cache=use_cache)
        x = x + attn_out
        x = x + self.ffn(self.ffn_norm(x))
        return (x, next_kv)


class SkynetSeedTransformerV1(nn.Module):
    """Own autoregressive Transformer decoder (`RoPE-GQA-SwiGLU`, tied embeddings, active Dropout in train())."""

    def __init__(self, cfg: SeedModelConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.tok_emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.layers = nn.ModuleList([SeedDecoderBlock(cfg) for _ in range(cfg.n_layers)])
        self.norm = RMSNorm(cfg.d_model, eps=cfg.norm_eps)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        if cfg.tie_word_embeddings:
            self.lm_head.weight = self.tok_emb.weight

        cos, sin = _build_rope_cache(
            cfg.max_seq_len,
            cfg.d_model // cfg.n_heads,
            cfg.rope_theta,
            torch.device("cpu"),
        )
        self.register_buffer("_rope_cos", cos, persistent=False)
        self.register_buffer("_rope_sin", sin, persistent=False)

    def init_from_scratch(self, seed: int = 20261230) -> None:
        torch.manual_seed(int(seed))
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(int(seed))
        for module in self.modules():
            if isinstance(module, nn.Linear):
                nn.init.normal_(module.weight, mean=0.0, std=0.02)
            elif isinstance(module, nn.Embedding):
                nn.init.normal_(module.weight, mean=0.0, std=0.02)
            elif isinstance(module, RMSNorm):
                nn.init.ones_(module.weight)
        if self.cfg.tie_word_embeddings:
            self.lm_head.weight = self.tok_emb.weight

    def count_trainable_params(self) -> int:
        return sum(p.numel() for p in self.parameters() if p.requires_grad)

    def forward(
        self,
        input_ids: torch.Tensor,
        *,
        labels: torch.Tensor | None = None,
        label_smoothing: float = 0.0,
        start_pos: int = 0,
        past_kvs: list[tuple[torch.Tensor, torch.Tensor]] | None = None,
        use_cache: bool = False,
    ) -> tuple[torch.Tensor, torch.Tensor | None, list[tuple[torch.Tensor, torch.Tensor]] | None]:
        seq_len = input_ids.shape[1]
        end_pos = start_pos + seq_len
        if end_pos > self._rope_cos.shape[0]:
            cos_full, sin_full = _build_rope_cache(
                max(end_pos, self.cfg.max_seq_len * 2),
                self.cfg.d_model // self.cfg.n_heads,
                self.cfg.rope_theta,
                input_ids.device,
            )
            self.register_buffer("_rope_cos", cos_full, persistent=False)
            self.register_buffer("_rope_sin", sin_full, persistent=False)

        cos = self._rope_cos[start_pos:end_pos]
        sin = self._rope_sin[start_pos:end_pos]
        x = self.tok_emb(input_ids)
        if self.training and self.cfg.dropout > 0.0:
            x = F.dropout(x, p=float(self.cfg.dropout), training=True)

        new_kvs: list[tuple[torch.Tensor, torch.Tensor]] | None = [] if use_cache else None
        for idx, layer in enumerate(self.layers):
            pkv = past_kvs[idx] if (past_kvs is not None and idx < len(past_kvs)) else None
            x, nkv = layer(x, cos, sin, past_kv=pkv, use_cache=use_cache)
            if use_cache and nkv is not None and new_kvs is not None:
                new_kvs.append(nkv)

        x = self.norm(x)
        logits = self.lm_head(x)
        loss: torch.Tensor | None = None
        if labels is not None:
            eff_ls = float(label_smoothing) if self.training else 0.0
            loss = F.cross_entropy(
                logits.float().view(-1, logits.size(-1)),
                labels.view(-1),
                ignore_index=-100,
                label_smoothing=max(0.0, min(0.25, eff_ls)),
            )
        return (logits, loss, new_kvs)


# ---------------------------------------------------------------------------
# Stratified Train/Val Dataset Split, Masking (`ignore_index=-100`), Diary & IO
# ---------------------------------------------------------------------------

def _atomic_write_json(path: Path, doc: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _compute_curriculum_fingerprint(lessons: list[dict]) -> str:
    h = hashlib.sha256()
    h.update(f"n={len(lessons)}\n".encode("utf-8"))
    for row in lessons:
        key = str(row.get("sha256") or f"{row.get('user_text')}|{row.get('intent_tag')}|{row.get('assistant_text')}")
        h.update((key + "\n").encode("utf-8"))
    return h.hexdigest()[:16]


def _expand_lesson_rows_runtime(lessons: list[dict]) -> list[dict]:
    """Expand base lessons with `<|system|><|calc|>` and paired `<|system|>голос:ж` / `голос:м` conditioning."""
    expanded: list[dict] = []
    for row in lessons:
        u = str(row.get("user_text") or "").strip()
        it = str(row.get("intent_tag") or "").strip()
        a = str(row.get("assistant_text") or "").strip()
        sys_t = str(row.get("system_tag") or "").strip()
        if not u or not it or not a:
            continue
        if sys_t:
            expanded.append({"user_text": u, "intent_tag": it, "assistant_text": a, "system_tag": sys_t})
            continue
        h_byte = hashlib.sha256(u.lower().replace("ё", "е").encode("utf-8")).digest()[0]
        if it == "reasoning.basic_math_logic":
            calc_res = _solve_neuro_symbolic_math_ru(u)
            if calc_res is not None and (calc_res.ok or calc_res.error == "division_by_zero"):
                ctag = calc_res.format_calc_tag()
                mod3 = h_byte % 3
                sys_calc = f"голос:ж {ctag}" if mod3 == 0 else (f"голос:м {ctag}" if mod3 == 1 else ctag)
                expanded.append(
                    {
                        "user_text": u,
                        "intent_tag": it,
                        "assistant_text": a,
                        "system_tag": sys_calc,
                    }
                )
                continue
        a_masc = _adapt_fem_to_masc_ru(a)
        if a_masc != a:
            expanded.append({"user_text": u, "intent_tag": it, "assistant_text": a, "system_tag": "голос:ж"})
            expanded.append({"user_text": u, "intent_tag": it, "assistant_text": a_masc, "system_tag": "голос:м"})
        else:
            mod4 = h_byte % 4
            sys_neutral = "голос:ж" if mod4 == 0 else ("голос:м" if mod4 == 1 else "")
            expanded.append({"user_text": u, "intent_tag": it, "assistant_text": a, "system_tag": sys_neutral})
    return expanded


def _encode_masked_rows(
    rows: list[dict],
    tok: _RuntimeBpeTokenizer,
    max_seq_len: int,
) -> list[tuple[list[int], list[int]]]:
    """Encode expanded rows and mask `<|bos|>[<|system|>...]<|user|>{prompt}` with `-100`."""
    pairs: list[tuple[list[int], list[int]]] = []
    for row in rows:
        u = str(row.get("user_text") or "").strip()
        it = str(row.get("intent_tag") or "").strip()
        a = str(row.get("assistant_text") or "").strip()
        sys_t = str(row.get("system_tag") or "").strip()
        if not u or not it or not a:
            continue
        sys_block = f"<|system|>{sys_t}" if sys_t else ""
        full_txt = f"<|bos|>{sys_block}<|user|>{u}<|intent|>{it}<|/intent|><|assistant|>{a}<|eos|>"
        ids = tok.encode(full_txt)
        if len(ids) > max_seq_len:
            ids = ids[: max_seq_len - 1] + [EOS_ID]
        if len(ids) < 6 or INTENT_OPEN_ID not in ids:
            continue
        intent_idx = ids.index(INTENT_OPEN_ID)
        inp = ids[:-1]
        lbl = [-100] * len(inp)
        start_supervise = max(0, intent_idx - 1)
        for pos in range(start_supervise, len(inp)):
            lbl[pos] = ids[pos + 1]
        if any(v != -100 for v in lbl):
            pairs.append((inp, lbl))
    return pairs


def _prepare_stratified_train_val_pairs(
    lessons: list[dict],
    tok: _RuntimeBpeTokenizer,
    max_seq_len: int,
    *,
    val_ratio: float = VAL_SPLIT_RATIO,
) -> tuple[list[tuple[list[int], list[int]]], list[tuple[list[int], list[int]]]]:
    """Deterministically stratify ~10% of each `<|intent|>` into `val_pairs` BEFORE gender expansion (0 data leak!)."""
    by_intent: dict[str, list[dict]] = {}
    for row in lessons:
        it = str(row.get("intent_tag") or "").strip()
        u = str(row.get("user_text") or "").strip()
        if not it or not u:
            continue
        by_intent.setdefault(it, []).append(row)

    train_base: list[dict] = []
    val_base: list[dict] = []
    for it in sorted(by_intent.keys()):
        bucket = sorted(
            by_intent[it],
            key=lambda r: hashlib.sha256(
                str(r.get("user_text") or "").strip().lower().replace("ё", "е").encode("utf-8")
            ).hexdigest(),
        )
        n_b = len(bucket)
        if n_b >= 5 and val_ratio > 0.0:
            n_val = max(1, int(round(float(n_b) * float(val_ratio))))
            val_base.extend(bucket[:n_val])
            train_base.extend(bucket[n_val:])
        else:
            train_base.extend(bucket)

    train_pairs = _encode_masked_rows(_expand_lesson_rows_runtime(train_base), tok, max_seq_len)
    val_pairs = _encode_masked_rows(_expand_lesson_rows_runtime(val_base), tok, max_seq_len)
    if not val_pairs and len(train_pairs) >= 10:
        cut = max(1, len(train_pairs) // 10)
        val_pairs = train_pairs[:cut]
        train_pairs = train_pairs[cut:]
    return (train_pairs, val_pairs)


def _prepare_masked_training_pairs(
    lessons: list[dict],
    tok: _RuntimeBpeTokenizer,
    max_seq_len: int,
) -> list[tuple[list[int], list[int]]]:
    train_p, _ = _prepare_stratified_train_val_pairs(lessons, tok, max_seq_len)
    return train_p


def _collate_batch(
    batch_items: list[tuple[list[int], list[int]]],
    device: torch.device,
) -> tuple[torch.Tensor, torch.Tensor, int]:
    max_len = max(len(x[0]) for x in batch_items)
    bsz = len(batch_items)
    inp_t = torch.full((bsz, max_len), PAD_ID, dtype=torch.long)
    lbl_t = torch.full((bsz, max_len), -100, dtype=torch.long)
    active_tokens = 0
    for r_i, (inp, lbl) in enumerate(batch_items):
        n = len(inp)
        inp_t[r_i, :n] = torch.tensor(inp, dtype=torch.long)
        lbl_t[r_i, :n] = torch.tensor(lbl, dtype=torch.long)
        active_tokens += n
    return (inp_t.to(device, non_blocking=True), lbl_t.to(device, non_blocking=True), active_tokens)


class _SeedRuntimeEngine:
    """Manages `SkynetSeedTransformerV1` on CUDA/CPU for both training (`--mode train`) and inference (`--mode infer`)."""

    def __init__(
        self,
        *,
        seed_dir: Path,
        mode: str,
        device_pref: str = "auto",
        weights_override: Path | None = None,
    ) -> None:
        self.seed_dir = seed_dir
        self.mode = mode
        self.nvml = _NvmlMonitor()
        if device_pref == "cpu":
            self.device = torch.device("cpu")
        elif device_pref == "cuda" and torch.cuda.is_available():
            self.device = torch.device("cuda")
        else:
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

        self.use_cuda = self.device.type == "cuda"
        self.amp_dtype = (
            (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16)
            if self.use_cuda
            else torch.float32
        )
        self.scaler = torch.amp.GradScaler("cuda", enabled=(self.use_cuda and self.amp_dtype == torch.float16))

        self.cfg = SeedModelConfig()
        self.tokenizer: _RuntimeBpeTokenizer | None = None
        self.model: SkynetSeedTransformerV1 | None = None
        self.optimizer: torch.optim.AdamW | None = None
        self.step: int = 0
        self.tokens_seen: int = 0
        self.loss_initial: float = 0.0
        self.loss_current: float = 0.0
        self.val_loss_initial: float = 0.0
        self.val_loss_current: float = 0.0
        self.best_val_loss: float = 999.0
        self.val_stall_streak: int = 0
        self.auto_stopped_overfit_guard: bool = False
        self.curriculum_fingerprint: str = ""
        self.trained_dual_gender: bool = False
        self.model_label: str = "Skynet-Seed v0.1"
        self.badge_label: str = "Skynet-Seed v0.1 · Своя сеть"
        self._cancel_event = threading.Event()
        self._pause_event = threading.Event()
        self._gpu_paused_event = threading.Event()
        self._gpu_paused_event.set()
        self._dataset_cache_key: tuple | None = None
        self._dataset_cache_val: tuple | None = None
        self._last_lessons_count: int = 0
        self.ram_ws_before_mib: float | None = None
        self.ram_ws_after_mib: float | None = None
        self.vram_mib: float = 0.0

        if (self.seed_dir / "tokenizer.json").is_file():
            if weights_override is not None and weights_override.is_file():
                self.load_existing(weights_override=weights_override)
            elif (self.seed_dir / "weights_latest.pt").is_file() or (self.seed_dir / "seed_manifest.json").is_file():
                self.load_existing()

    def refresh_vram_mib(self) -> float:
        if not self.use_cuda or self.model is None:
            self.vram_mib = 0.0
            return 0.0
        dxgi_v = _query_dxgi_own_vram_mib()
        if dxgi_v is not None and dxgi_v > 4.0:
            self.vram_mib = round(float(dxgi_v), 1)
            return self.vram_mib
        nvml_v = self.nvml.query_own_vram_mib()
        if nvml_v is not None and nvml_v > 4.0:
            self.vram_mib = round(float(nvml_v), 1)
            return self.vram_mib
        try:
            alloc = float(torch.cuda.memory_reserved(0)) / (1024.0 * 1024.0)
            self.vram_mib = round(max(24.0, alloc), 1)
        except Exception:
            self.vram_mib = 36.0
        return self.vram_mib

    def query_gpu_temp_c(self) -> float | None:
        return self.nvml.query_temp_c()

    def _build_optimizer(self, lr: float = 6e-4) -> torch.optim.AdamW:
        assert self.model is not None
        decay_params = [p for p in self.model.parameters() if p.requires_grad and p.ndim >= 2]
        nodecay_params = [p for p in self.model.parameters() if p.requires_grad and p.ndim < 2]
        return torch.optim.AdamW(
            [
                {"params": decay_params, "weight_decay": 0.01},
                {"params": nodecay_params, "weight_decay": 0.0},
            ],
            lr=lr,
            betas=(0.9, 0.95),
        )

    def load_existing(self, weights_override: Path | None = None) -> None:
        tok_path = self.seed_dir / "tokenizer.json"
        w_path = weights_override if weights_override is not None else (self.seed_dir / "weights_latest.pt")
        man_path = self.seed_dir / "seed_manifest.json"
        mdoc: dict = {}
        if man_path.is_file():
            try:
                mdoc = json.loads(man_path.read_text(encoding="utf-8"))
                self.model_label = str(mdoc.get("display_name") or self.model_label)
                self.badge_label = str(mdoc.get("badge_label") or self.badge_label)
                if not weights_override and mdoc.get("weights_file"):
                    cand_w = self.seed_dir / str(mdoc["weights_file"])
                    if cand_w.is_file():
                        w_path = cand_w
            except Exception:
                mdoc = {}

        self.tokenizer = _RuntimeBpeTokenizer.load(tok_path)
        ckpt = torch.load(str(w_path), map_location="cpu", weights_only=True)
        raw_cfg = ckpt.get("config") if isinstance(ckpt, dict) else None
        if isinstance(raw_cfg, dict):
            self.cfg = SeedModelConfig(**{k: raw_cfg[k] for k in SeedModelConfig.__dataclass_fields__ if k in raw_cfg})
        else:
            self.cfg = SeedModelConfig(vocab_size=self.tokenizer.vocab_size)

        model = SkynetSeedTransformerV1(self.cfg)
        state_dict = ckpt["state_dict"] if (isinstance(ckpt, dict) and "state_dict" in ckpt) else ckpt
        model.load_state_dict(state_dict, strict=True)
        if self.mode == "infer" and self.use_cuda:
            model = model.to(device=self.device, dtype=self.amp_dtype)
            model.eval()
        else:
            model = model.to(device=self.device, dtype=torch.float32)
            if self.mode == "infer":
                model.eval()
        self.model = model
        self.optimizer = None if self.mode == "infer" else self._build_optimizer(lr=6e-4)

        meta_src = ckpt if isinstance(ckpt, dict) else {}
        self.step = int(meta_src.get("step") if meta_src.get("step") is not None else mdoc.get("step", 0))
        self.tokens_seen = int(meta_src.get("tokens_seen") or mdoc.get("tokens_seen") or 0)
        self.loss_initial = float(meta_src.get("loss_initial") or mdoc.get("loss_initial") or 0.0)
        self.loss_current = float(meta_src.get("loss_current") or mdoc.get("loss_current") or 0.0)
        self.val_loss_initial = float(meta_src.get("val_loss_initial") or mdoc.get("val_loss_initial") or self.loss_initial)
        self.val_loss_current = float(meta_src.get("val_loss_current") or mdoc.get("val_loss_current") or 0.0)
        self.best_val_loss = float(meta_src.get("best_val_loss") or mdoc.get("best_val_loss") or (self.val_loss_current if self.val_loss_current > 0 else 999.0))
        self.val_stall_streak = int(meta_src.get("val_stall_streak") or mdoc.get("val_stall_streak") or 0)
        self.auto_stopped_overfit_guard = bool(
            meta_src.get("auto_stopped_overfit_guard")
            if "auto_stopped_overfit_guard" in meta_src
            else mdoc.get("auto_stopped_overfit_guard", False)
        )
        self.curriculum_fingerprint = str(meta_src.get("curriculum_fingerprint") or mdoc.get("curriculum_fingerprint") or "")
        self.trained_dual_gender = bool(
            meta_src.get("trained_dual_gender")
            if "trained_dual_gender" in meta_src
            else mdoc.get("trained_dual_gender", False)
        )

        self.ram_ws_before_mib = _query_process_working_set_mib()
        if self.use_cuda:
            _trim_process_working_set_win32()
        self.ram_ws_after_mib = _query_process_working_set_mib()
        self.refresh_vram_mib()

    def _load_lessons_and_probes(self) -> tuple[list[dict], list[dict]]:
        curr_path = self.seed_dir / "curriculum_cache.jsonl"
        lessons: list[dict] = []
        if curr_path.is_file():
            for ln in curr_path.read_text(encoding="utf-8").splitlines():
                s = ln.strip()
                if s:
                    lessons.append(json.loads(s))
        teacher_path = self.seed_dir / "teacher_lessons.jsonl"
        if teacher_path.is_file():
            for ln in teacher_path.read_text(encoding="utf-8").splitlines():
                s = ln.strip()
                if s:
                    lessons.append(json.loads(s))
        probes_path = self.seed_dir / "benchmark_probes.json"
        probes: list[dict] = []
        if probes_path.is_file():
            probes = json.loads(probes_path.read_text(encoding="utf-8"))
        self._last_lessons_count = len(lessons)
        return (lessons, probes)

    def _get_cached_dataset_bundle(
        self,
    ) -> tuple[list[dict], list[dict], str, list[tuple[list[int], list[int]]], list[tuple[list[int], list[int]]]]:
        assert self.tokenizer is not None
        curr_path = self.seed_dir / "curriculum_cache.jsonl"
        teacher_path = self.seed_dir / "teacher_lessons.jsonl"
        probes_path = self.seed_dir / "benchmark_probes.json"
        c_st = curr_path.stat() if curr_path.is_file() else None
        t_st = teacher_path.stat() if teacher_path.is_file() else None
        p_st = probes_path.stat() if probes_path.is_file() else None
        cache_key = (
            (c_st.st_mtime_ns, c_st.st_size) if c_st else None,
            (t_st.st_mtime_ns, t_st.st_size) if t_st else None,
            (p_st.st_mtime_ns, p_st.st_size) if p_st else None,
            id(self.tokenizer),
            self.cfg.max_seq_len,
        )
        if self._dataset_cache_key == cache_key and self._dataset_cache_val is not None:
            return self._dataset_cache_val  # type: ignore[return-value]
        lessons, probes = self._load_lessons_and_probes()
        fp = _compute_curriculum_fingerprint(lessons)
        train_pairs, val_pairs = _prepare_stratified_train_val_pairs(lessons, self.tokenizer, self.cfg.max_seq_len)
        bundle = (lessons, probes, fp, train_pairs, val_pairs)
        self._dataset_cache_key = cache_key
        self._dataset_cache_val = bundle
        return bundle

    @torch.no_grad()
    def evaluate_loss(self, pairs: list[tuple[list[int], list[int]]], max_items: int = 160) -> float:
        assert self.model is not None
        if not pairs:
            return 0.0
        was_training = self.model.training
        self.model.eval()
        cap = max(1, min(len(pairs), max_items))
        stride = max(1, len(pairs) // cap)
        subset = [pairs[(i * stride) % len(pairs)] for i in range(cap)]
        losses: list[float] = []
        for i in range(0, len(subset), 16):
            inp_t, lbl_t, _ = _collate_batch(subset[i : i + 16], self.device)
            if self.use_cuda:
                with torch.amp.autocast("cuda", dtype=self.amp_dtype):
                    _, loss, _ = self.model(inp_t, labels=lbl_t, label_smoothing=0.0)
            else:
                _, loss, _ = self.model(inp_t, labels=lbl_t, label_smoothing=0.0)
            if loss is not None and math.isfinite(float(loss.item())):
                losses.append(float(loss.item()))
        if was_training:
            self.model.train()
        return round(sum(losses) / max(1, len(losses)), 4) if losses else 0.0

    @torch.no_grad()
    def generate_one(
        self,
        user_prompt: str,
        *,
        max_new_tokens: int = 96,
        temperature: float = 0.0,
        top_p: float = 0.90,
        repeat_penalty: float = 1.03,
        no_repeat_ngram_size: int = 6,
        voice_gender: str = "",
        allow_calc: bool = True,
        on_delta=None,
        on_intent=None,
    ) -> dict:
        assert self.model is not None and self.tokenizer is not None
        self._cancel_event.clear()
        was_training = self.model.training
        self.model.eval()
        t0 = time.perf_counter()
        first_vis_t: float | None = None
        first_any_t: float | None = None

        clean_prompt = str(user_prompt or "").strip()
        calc_res = _solve_neuro_symbolic_math_ru(clean_prompt) if (allow_calc and self.step > 0) else None
        calc_used = bool(calc_res is not None and (calc_res.ok or calc_res.error in ("division_by_zero", "power_overflow_guard")))
        has_num_slot = bool(self.step > 0 and (not calc_used) and _has_action_hint_numeric_slot(clean_prompt))

        # Build prefix conditioning (`<|system|>голос:ж/м` + `<|calc|>...<|/calc|>` on dual-gender/0.9.45 models;
        # keep pure `<|bos|><|user|>...` on legacy 0.9.44 checkpoints so 0.9.44 checkpoints keep 100% compatibility!)
        g_norm = str(voice_gender or "").strip().lower()
        is_male_req = g_norm in ("m", "м", "male", "masc", "masculine", "голос:м")
        is_fem_req = g_norm in ("f", "ж", "female", "fem", "feminine", "голос:ж")
        sys_tags: list[str] = []
        if self.trained_dual_gender:
            if is_male_req:
                sys_tags.append("голос:м")
            elif is_fem_req:
                sys_tags.append("голос:ж")
            if calc_used and calc_res is not None:
                sys_tags.append(calc_res.format_calc_tag())
        sys_block = f"<|system|>{' '.join(sys_tags)}" if sys_tags else ""
        prefix_str = f"<|bos|>{sys_block}<|user|>{clean_prompt}<|intent|>"

        prompt_ids = self.tokenizer.encode(prefix_str)
        max_prompt = max(32, self.cfg.max_seq_len - 48)
        if len(prompt_ids) > max_prompt:
            prompt_ids = [BOS_ID, USER_ID] + prompt_ids[-(max_prompt - 3) : -1] + [INTENT_OPEN_ID]

        eff_max = max(8, min(int(max_new_tokens), self.cfg.max_seq_len - len(prompt_ids)))
        filt = _SeedStreamFilter(self.tokenizer)
        generated_ids: list[int] = []
        ans_content_ids: list[int] = []
        saw_assistant = False
        vis_parts: list[str] = []
        cancelled = False
        defer_deltas = bool(calc_used or has_num_slot or (is_male_req and not self.trained_dual_gender))
        ngram_n = max(0, int(no_repeat_ngram_size))

        cur_input = torch.tensor([prompt_ids], dtype=torch.long, device=self.device)
        past_kvs = None
        cur_pos = 0

        try:
            for _step_i in range(eff_max):
                if self._cancel_event.is_set():
                    cancelled = True
                    break
                if self.use_cuda:
                    with torch.amp.autocast("cuda", dtype=self.amp_dtype):
                        logits, _, past_kvs = self.model(
                            cur_input,
                            start_pos=cur_pos,
                            past_kvs=past_kvs,
                            use_cache=True,
                        )
                else:
                    logits, _, past_kvs = self.model(
                        cur_input,
                        start_pos=cur_pos,
                        past_kvs=past_kvs,
                        use_cache=True,
                    )
                cur_pos += cur_input.shape[1]
                next_logits = logits[0, -1, :].float()

                # 1. Mild repetition penalty over recent lexical content tokens (never penalizing spaces or code punctuation!)
                if repeat_penalty > 1.001 and ans_content_ids:
                    seen_recent = {
                        tid
                        for tid in ans_content_ids[-48:]
                        if self.tokenizer.token_to_bytes(tid) not in (b" ", b"`", b"'", b'"', b"(", b")", b",", b".", b":")
                    }
                    if seen_recent:
                        idx_t = torch.tensor(list(seen_recent), dtype=torch.long, device=self.device)
                        vals = next_logits[idx_t]
                        next_logits[idx_t] = torch.where(vals > 0, vals / repeat_penalty, vals * repeat_penalty)

                # 2. Strict `no_repeat_ngram_size` (default 6 BPE tokens) + 2-step consecutive bigram anti-stutter guard!
                if ngram_n >= 2 and len(ans_content_ids) >= ngram_n - 1:
                    tail_prefix = tuple(ans_content_ids[-(ngram_n - 1) :])
                    banned_ids: set[int] = set()
                    limit_scan = len(ans_content_ids) - ngram_n + 1
                    for k_idx in range(limit_scan):
                        if tuple(ans_content_ids[k_idx : k_idx + ngram_n - 1]) == tail_prefix:
                            banned_ids.add(ans_content_ids[k_idx + ngram_n - 1])
                    for bid in banned_ids:
                        next_logits[bid] = -1e9

                # Honest 2-step bigram anti-stutter guard: only block 3rd consecutive cycle `[A, B, A, B]` -> ban `A`
                # (preserving legitimate `[A, B, A]` repetitions inside code spans like `encoding='utf-8'` and `[x * x for x ...]`)
                if (
                    len(ans_content_ids) >= 4
                    and ans_content_ids[-1] == ans_content_ids[-3]
                    and ans_content_ids[-2] == ans_content_ids[-4]
                ):
                    next_logits[ans_content_ids[-2]] = -1e9
                if (
                    len(ans_content_ids) >= 5
                    and ans_content_ids[-1] == ans_content_ids[-3] == ans_content_ids[-5]
                    and ans_content_ids[-2] == ans_content_ids[-4]
                ):
                    next_logits[ans_content_ids[-2]] = -1e9
                # Single alphabetic token triple-repeat guard (`[A, A]` -> block 3rd `A` ONLY for alphabetic tokens)
                if len(ans_content_ids) >= 2 and ans_content_ids[-1] == ans_content_ids[-2]:
                    tb = self.tokenizer.token_to_bytes(ans_content_ids[-1])
                    if tb:
                        ts = tb.decode("utf-8", errors="ignore").strip()
                        if ts and any(ch.isalpha() for ch in ts):
                            next_logits[ans_content_ids[-1]] = -1e9

                # Never emit PAD/BOS/USER/SYSTEM during answer continuation
                next_logits[PAD_ID] = -1e9
                next_logits[BOS_ID] = -1e9
                next_logits[SYSTEM_ID] = -1e9
                next_logits[USER_ID] = -1e9

                if temperature <= 0.02:
                    next_id = int(torch.argmax(next_logits).item())
                else:
                    scaled = next_logits / float(max(0.05, min(temperature, 1.5)))
                    probs = F.softmax(scaled, dim=-1)
                    if 0.05 < top_p < 0.999:
                        sorted_probs, sorted_idx = torch.sort(probs, descending=True)
                        cum = torch.cumsum(sorted_probs, dim=-1)
                        mask = cum - sorted_probs > float(top_p)
                        sorted_probs[mask] = 0.0
                        sorted_probs = sorted_probs / sorted_probs.sum().clamp_min(1e-8)
                        pick = int(torch.multinomial(sorted_probs, num_samples=1).item())
                        next_id = int(sorted_idx[pick].item())
                    else:
                        next_id = int(torch.multinomial(probs, num_samples=1).item())

                now_t = time.perf_counter()
                if first_any_t is None:
                    first_any_t = now_t
                if next_id == EOS_ID:
                    generated_ids.append(next_id)
                    break

                generated_ids.append(next_id)
                if next_id == ASSISTANT_ID:
                    saw_assistant = True
                elif saw_assistant and next_id >= BYTE_TOKEN_OFFSET:
                    ans_content_ids.append(next_id)

                new_intent, vis_delta = filt.feed(next_id)
                if new_intent and on_intent is not None:
                    eff_it = "reasoning.basic_math_logic" if calc_used else new_intent
                    on_intent(eff_it)
                if vis_delta:
                    if first_vis_t is None:
                        first_vis_t = now_t
                    vis_parts.append(vis_delta)
                    if (not defer_deltas) and on_delta is not None:
                        on_delta(vis_delta)

                cur_input = torch.tensor([[next_id]], dtype=torch.long, device=self.device)
        finally:
            if was_training:
                self.model.train()

        if not cancelled:
            tail = filt.flush()
            if tail:
                if first_vis_t is None:
                    first_vis_t = time.perf_counter()
                vis_parts.append(tail)
                if (not defer_deltas) and on_delta is not None:
                    on_delta(tail)

        final_text = "".join(vis_parts).strip()
        pred_intent = filt.predicted_intent

        # Neuro-Symbolic AST `<|calc|>` Exactness Verification & Completion (operands, inline & parenthetical eqs verified!)
        if (not cancelled) and calc_used and calc_res is not None:
            pred_intent = "reasoning.basic_math_logic"
            if not calc_res.ok:
                final_text = calc_res.russian_summary
            else:
                norm_p = _replace_ru_num_spans(_re.sub(r"(?<=\d),(?=\d)", ".", clean_prompt))
                prompt_nums = _re.findall(r"(?<![A-Za-zА-Яа-яЁё_])-?\d+(?:\.\d+)?", norm_p)
                expr_nums = _re.findall(r"-?\d+(?:\.\d+)?", calc_res.expr_str)
                text_nums = _re.findall(r"(?<![A-Za-zА-Яа-яЁё_])-?\d+(?:\.\d+)?", final_text)
                allowed_nums = set(prompt_nums) | set(expr_nums) | {calc_res.result_str}
                need_ops = set(prompt_nums) | set(expr_nums)
                has_alien_num = any(n not in allowed_nums for n in text_nums)
                missing_operand = any(text_nums.count(n) < prompt_nums.count(n) for n in set(prompt_nums))
                stated_results = _re.findall(
                    r"(?:=|равн[оаы]?|равен|получится|будет|ответ:?)\s*(-?\d+(?:\.\d+)?)",
                    final_text.lower(),
                )
                bad_result = (not stated_results) or any(r != calc_res.result_str for r in stated_results)
                bad_inline_eq = False
                for m_eq in _re.finditer(r"([0-9+\-*/×·÷−–^().\s]{3,})\s*=\s*(-?\d+(?:\.\d+)?)", final_text):
                    lhs_raw = (
                        m_eq.group(1)
                        .replace("×", "*")
                        .replace("·", "*")
                        .replace("÷", "/")
                        .replace("−", "-")
                        .replace("–", "-")
                        .replace("^", "**")
                    )
                    ev_lhs = _safe_eval_expr(lhs_raw)
                    if (not ev_lhs.ok) or ev_lhs.result_str != m_eq.group(2) or m_eq.group(2) != calc_res.result_str:
                        bad_inline_eq = True
                        break
                if not bad_inline_eq:
                    expr_pretty = calc_res.expr_str.replace("**", "^").replace("*", "×")
                    for m_par in _re.finditer(r"\(([0-9+\-*/×·÷−–^.\s=]+)\)", final_text):
                        inner = m_par.group(1).strip()
                        if not _re.search(r"(?<=\d)\s*[+\-*/×·÷−–^]\s*(?=-?\d)", inner):
                            continue
                        before_ch = final_text[: m_par.start()].rstrip()[-1:] if m_par.start() > 0 else ""
                        after_ch = final_text[m_par.end() :].lstrip()[:1]
                        if (before_ch in "+-*/×·÷−–^" or after_ch in "+-*/×·÷−–^") and (
                            m_par.group(0).replace("×", "*") in calc_res.expr_str or m_par.group(0) in expr_pretty
                        ):
                            continue
                        if "=" not in inner:
                            bad_inline_eq = True
                            break
                        eq_parts = inner.split("=")
                        if len(eq_parts) != 2:
                            bad_inline_eq = True
                            break
                        lhs_s, rhs_s = eq_parts[0].strip(), eq_parts[1].strip()
                        lhs_norm = (
                            lhs_s.replace("×", "*")
                            .replace("·", "*")
                            .replace("÷", "/")
                            .replace("−", "-")
                            .replace("–", "-")
                            .replace("^", "**")
                        )
                        ev_par = _safe_eval_expr(lhs_norm)
                        lhs_nums = _re.findall(r"-?\d+(?:\.\d+)?", lhs_norm)
                        if (
                            (not ev_par.ok)
                            or ev_par.result_str != rhs_s
                            or rhs_s != calc_res.result_str
                            or (need_ops and any(n not in need_ops for n in lhs_nums))
                            or (len(prompt_nums) >= 2 and any(lhs_nums.count(n) < prompt_nums.count(n) for n in set(prompt_nums)))
                        ):
                            bad_inline_eq = True
                            break
                if has_alien_num or missing_operand or bad_result or bad_inline_eq or len(final_text) < 4:
                    final_text = calc_res.russian_summary

        # Neuro-Symbolic Numeric Slot Verification for A2 Timer & Volume Hints (`12 минут`, `25 процентов`, ...)
        if (not cancelled) and self.step > 0 and pred_intent in ("action_hint.timer_reminder", "action_hint.media_volume"):
            final_text = _sync_action_hint_numeric_slots(clean_prompt, pred_intent, final_text)

        # Dual-gender morphological consistency guarantee when masculine voice requested
        if (not cancelled) and is_male_req and final_text:
            final_text = _adapt_fem_to_masc_ru(final_text)

        # Clean up any orphan closing `»` or trailing unmatched `«`
        if (not cancelled) and final_text:
            final_text = _fix_orphan_guillemets(final_text)

        if (not cancelled) and defer_deltas and on_delta is not None and final_text:
            on_delta(final_text)

        elapsed_s = max(1e-4, time.perf_counter() - t0)
        ttft_ms = round(((first_vis_t or first_any_t or time.perf_counter()) - t0) * 1000.0, 1)
        gen_s = max(1e-4, time.perf_counter() - (first_any_t or t0))
        n_tok = len(generated_ids)
        tok_s = round(float(n_tok) / gen_s, 1) if n_tok >= 2 else round(float(n_tok) / elapsed_s, 1)
        return {
            "cancelled": cancelled,
            "text": final_text,
            "predicted_intent": pred_intent,
            "calc_used": calc_used,
            "tokens": n_tok,
            "ttft_ms": ttft_ms,
            "elapsed_ms": round(elapsed_s * 1000.0, 1),
            "tok_per_sec": tok_s,
            "vram_mib": self.refresh_vram_mib(),
        }

    def _capture_diary_entry(
        self,
        *,
        label: str,
        probes: list[dict],
        loss_val: float,
        val_loss: float = 0.0,
        random_babble: bool = False,
    ) -> dict:
        samples: list[dict] = []
        for pr in probes:
            q_txt = str(pr.get("user_text") or "")
            res = self.generate_one(
                q_txt,
                max_new_tokens=36 if random_babble else 84,
                temperature=0.95 if random_babble else 0.0,
                repeat_penalty=1.0 if random_babble else 1.03,
                no_repeat_ngram_size=0 if random_babble else 6,
                voice_gender="" if random_babble else "f",
                allow_calc=not random_babble,
            )
            ans_preview = res["text"][:220]
            samples.append(
                {
                    "probe_id": str(pr.get("probe_id") or ""),
                    "title_ru": str(pr.get("title_ru") or ""),
                    "user_text": q_txt,
                    "expected_intent": str(pr.get("expected_intent") or ""),
                    "predicted_intent": res["predicted_intent"],
                    "answer_text": ans_preview,
                }
            )
        return {
            "step": self.step,
            "label": label,
            "loss": round(float(loss_val), 4),
            "val_loss": round(float(val_loss), 4),
            "tokens_seen": self.tokens_seen,
            "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "samples": samples,
        }

    def _save_weights_and_manifest(self, *, save_milestone: bool = False, diary_entry: dict | None = None) -> str:
        assert self.model is not None and self.tokenizer is not None
        self.seed_dir.mkdir(parents=True, exist_ok=True)
        fp16_state = {k: v.detach().to(device="cpu", dtype=torch.float16) for k, v in self.model.state_dict().items()}
        payload = {
            "schema": "skynet-seed-pt-v1",
            "config": asdict(self.cfg),
            "step": self.step,
            "tokens_seen": self.tokens_seen,
            "loss_initial": round(float(self.loss_initial), 4),
            "loss_current": round(float(self.loss_current), 4),
            "val_loss_initial": round(float(self.val_loss_initial), 4),
            "val_loss_current": round(float(self.val_loss_current), 4),
            "best_val_loss": round(float(self.best_val_loss), 4),
            "val_stall_streak": int(self.val_stall_streak),
            "auto_stopped_overfit_guard": bool(self.auto_stopped_overfit_guard),
            "curriculum_fingerprint": self.curriculum_fingerprint,
            "trained_dual_gender": bool(self.trained_dual_gender),
            "state_dict": fp16_state,
        }
        buf = io.BytesIO()
        torch.save(payload, buf)
        raw_pt = buf.getvalue()
        w_sha = hashlib.sha256(raw_pt).hexdigest()
        w_latest = self.seed_dir / "weights_latest.pt"
        tmp_w = self.seed_dir / f".weights_latest.{os.getpid()}.tmp"
        tmp_w.write_bytes(raw_pt)
        os.replace(tmp_w, w_latest)

        if save_milestone:
            ms_dir = self.seed_dir / "milestones"
            ms_dir.mkdir(parents=True, exist_ok=True)
            ms_file = ms_dir / f"step_{self.step:06d}.pt"
            if not ms_file.exists():
                tmp_m = ms_dir / f".{ms_file.name}.{os.getpid()}.tmp"
                tmp_m.write_bytes(raw_pt)
                os.replace(tmp_m, ms_file)

        if diary_entry is not None:
            diary_path = self.seed_dir / "growth_diary.json"
            diary_list: list[dict] = []
            if diary_path.is_file():
                try:
                    loaded_d = json.loads(diary_path.read_text(encoding="utf-8"))
                    if isinstance(loaded_d, list):
                        diary_list = loaded_d
                except Exception:
                    diary_list = []
            diary_list = [d for d in diary_list if int(d.get("step", -1)) != int(diary_entry["step"])]
            diary_list.append(diary_entry)
            diary_list.sort(key=lambda d: int(d.get("step", 0)))
            _atomic_write_json(diary_path, diary_list)

        n_params = self.model.count_trainable_params()
        lessons_cnt = self._last_lessons_count
        if lessons_cnt <= 0:
            lessons, _ = self._load_lessons_and_probes()
            lessons_cnt = len(lessons)
        manifest_doc = {
            "schema": "skynet-seed-manifest-v1",
            "id": "skynet-seed-v0.1",
            "display_name": "Skynet-Seed v0.1",
            "badge_label": "Skynet-Seed v0.1 · Своя сеть",
            "format": "pytorch",
            "license": "SkynetVS-Own",
            "architecture": "SkynetSeedTransformerV1 · RoPE-GQA-SwiGLU",
            "stage": 0,
            "weights_file": "weights_latest.pt",
            "weights_sha256": w_sha,
            "tokenizer_file": "tokenizer.json",
            "params_count": n_params,
            "vocab_size": self.cfg.vocab_size,
            "config": asdict(self.cfg),
            "step": self.step,
            "tokens_seen": self.tokens_seen,
            "loss_initial": round(float(self.loss_initial), 4),
            "loss_current": round(float(self.loss_current), 4),
            "val_loss_initial": round(float(self.val_loss_initial), 4),
            "val_loss_current": round(float(self.val_loss_current), 4),
            "best_val_loss": round(float(self.best_val_loss), 4),
            "val_stall_streak": int(self.val_stall_streak),
            "auto_stopped_overfit_guard": bool(self.auto_stopped_overfit_guard),
            "curriculum_fingerprint": self.curriculum_fingerprint,
            "trained_dual_gender": bool(self.trained_dual_gender),
            "lessons_count": lessons_cnt,
            "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        _atomic_write_json(self.seed_dir / "seed_manifest.json", manifest_doc)
        return w_sha

    def init_from_scratch(self, *, random_seed: int = 20261230) -> dict:
        tok_path = self.seed_dir / "tokenizer.json"
        if not tok_path.is_file():
            raise FileNotFoundError(f"tokenizer_missing: {tok_path}")
        self.tokenizer = _RuntimeBpeTokenizer.load(tok_path)
        self.cfg = SeedModelConfig(vocab_size=self.tokenizer.vocab_size, dropout=0.08)
        model = SkynetSeedTransformerV1(self.cfg)
        model.init_from_scratch(seed=int(random_seed))
        model = model.to(device=self.device, dtype=torch.float32)
        self.model = model
        self.optimizer = self._build_optimizer(lr=6e-4)
        self.step = 0
        self.tokens_seen = 0
        self.trained_dual_gender = True
        self.auto_stopped_overfit_guard = False
        self.val_stall_streak = 0

        with torch.no_grad():
            probe_x = torch.arange(10, 34, dtype=torch.long, device=self.device).unsqueeze(0)
            self.model.train()
            tr_o1, _, _ = self.model(probe_x)
            tr_o2, _, _ = self.model(probe_x)
            dropout_train_diff = float((tr_o1 - tr_o2).abs().max().item())
            self.model.eval()
            ev_o1, _, _ = self.model(probe_x)
            ev_o2, _, _ = self.model(probe_x)
            dropout_eval_diff = float((ev_o1 - ev_o2).abs().max().item())

        lessons, probes, fp, train_pairs, val_pairs = self._get_cached_dataset_bundle()
        self.curriculum_fingerprint = fp
        self.loss_initial = self.evaluate_loss(train_pairs, max_items=80)
        self.val_loss_initial = self.evaluate_loss(val_pairs, max_items=80)
        self.loss_current = self.loss_initial
        self.val_loss_current = self.val_loss_initial
        self.best_val_loss = self.val_loss_initial

        diary_path = self.seed_dir / "growth_diary.json"
        if diary_path.is_file():
            try:
                diary_path.unlink()
            except OSError:
                pass
        diary0 = self._capture_diary_entry(
            label="Шаг 0 · Рождение (случайные веса)",
            probes=probes,
            loss_val=self.loss_initial,
            val_loss=self.val_loss_initial,
            random_babble=True,
        )
        w_sha = self._save_weights_and_manifest(save_milestone=True, diary_entry=diary0)
        if self.use_cuda:
            _trim_process_working_set_win32()
        return {
            "step": 0,
            "params_count": self.model.count_trainable_params(),
            "vocab_size": self.cfg.vocab_size,
            "dropout": self.cfg.dropout,
            "label_smoothing": LABEL_SMOOTHING_TRAIN,
            "dropout_train_diff": round(dropout_train_diff, 6),
            "dropout_eval_diff": round(dropout_eval_diff, 6),
            "loss_initial": self.loss_initial,
            "loss_current": self.loss_current,
            "val_loss_initial": self.val_loss_initial,
            "val_loss_current": self.val_loss_current,
            "tokens_seen": 0,
            "lessons_count": len(lessons),
            "train_pairs_count": len(train_pairs),
            "val_pairs_count": len(val_pairs),
            "weights_sha256": w_sha,
            "device": str(self.device),
            "vram_mib": self.refresh_vram_mib(),
            "gpu_temp_c": self.query_gpu_temp_c(),
            "diary_step0": diary0,
        }

    def train_steps(
        self,
        *,
        steps: int = 320,
        batch_size: int = 24,
        lr: float = 6e-4,
        diary_milestones: list[int] | None = None,
        temp_override_c: float | None = None,
        on_progress=None,
    ) -> dict:
        if self.model is None or self.tokenizer is None:
            self.load_existing()
        assert self.model is not None and self.tokenizer is not None
        if self.optimizer is None:
            self.optimizer = self._build_optimizer(lr=lr)

        self._pause_event.clear()
        lessons, probes, cur_fp, train_pairs, val_pairs = self._get_cached_dataset_bundle()
        if cur_fp != self.curriculum_fingerprint:
            self.curriculum_fingerprint = cur_fp
            self.val_stall_streak = 0
            self.auto_stopped_overfit_guard = False
            self.best_val_loss = max(self.val_loss_current, 999.0)
        elif self.auto_stopped_overfit_guard:
            return {
                "paused": False,
                "auto_stopped_overfit_guard": True,
                "steps_done": 0,
                "step": self.step,
                "tokens_seen": self.tokens_seen,
                "loss_initial": self.loss_initial,
                "loss_current": self.loss_current,
                "val_loss_initial": self.val_loss_initial,
                "val_loss_current": self.val_loss_current,
                "best_val_loss": round(float(self.best_val_loss), 4),
                "val_stall_streak": self.val_stall_streak,
                "lr": 0.0,
                "thermostat_pauses": 0,
                "gpu_temp_c": temp_override_c if temp_override_c is not None else self.query_gpu_temp_c(),
                "vram_mib": self.refresh_vram_mib(),
                "elapsed_ms": 0.0,
                "weights_sha256": "",
            }
        if not train_pairs:
            raise ValueError("empty_curriculum_pairs")

        self.trained_dual_gender = True
        target_steps = max(1, int(steps))
        bsz = max(4, min(int(batch_size), 32))
        grad_accum = 2 if len(train_pairs) >= 1800 else 1
        scaled_lr = float(lr) * (1.38 if grad_accum == 2 else 1.0)
        start_step = self.step
        if start_step > 0:
            eff_base_lr = max(1.8e-4, scaled_lr / (1.0 + float(start_step) / 520.0))
            warmup_steps = 6
        else:
            eff_base_lr = scaled_lr
            warmup_steps = 12
        min_lr = eff_base_lr * 0.32
        milestone_set = set(diary_milestones or [100, 320, 640, 960])

        rng = random.Random(20261230 + self.step * 17)
        deck = list(train_pairs)
        rng.shuffle(deck)
        cursor = 0

        self.model.train()
        t_start = time.perf_counter()
        paused = False
        auto_stopped = False
        thermostat_pauses = 0
        cur_lr = eff_base_lr
        recent_losses: list[float] = (
            [float(self.loss_current)] * 8 if (self.step > 0 and self.loss_current > 0.0) else []
        )
        last_temp_c = temp_override_c if temp_override_c is not None else self.query_gpu_temp_c()

        for local_i in range(target_steps):
            if self._pause_event.is_set():
                paused = True
                break

            if local_i < warmup_steps:
                cur_lr = eff_base_lr * float(local_i + 1) / float(warmup_steps)
            else:
                prog = float(local_i - warmup_steps) / float(max(1, target_steps - warmup_steps))
                cur_lr = min_lr + 0.5 * (eff_base_lr - min_lr) * (1.0 + math.cos(math.pi * min(1.0, prog)))
            for pg in self.optimizer.param_groups:
                pg["lr"] = cur_lr

            self.optimizer.zero_grad(set_to_none=True)
            step_toks = 0
            raw_nll_sum = 0.0
            for _acc_i in range(grad_accum):
                if self._pause_event.is_set():
                    paused = True
                    break
                batch_items: list[tuple[list[int], list[int]]] = []
                while len(batch_items) < bsz:
                    if cursor >= len(deck):
                        rng.shuffle(deck)
                        cursor = 0
                    batch_items.append(deck[cursor])
                    cursor += 1

                inp_t, lbl_t, batch_toks = _collate_batch(batch_items, self.device)
                step_toks += int(batch_toks)
                if self.use_cuda:
                    with torch.amp.autocast("cuda", dtype=self.amp_dtype):
                        logits_b, loss_raw, _ = self.model(inp_t, labels=lbl_t, label_smoothing=LABEL_SMOOTHING_TRAIN)
                    assert loss_raw is not None
                    loss = loss_raw / float(grad_accum)
                    with torch.no_grad():
                        raw_nll_sum += float(
                            F.cross_entropy(
                                logits_b.detach().float().view(-1, logits_b.size(-1)),
                                lbl_t.view(-1),
                                ignore_index=-100,
                            ).item()
                        )
                    if self.scaler.is_enabled():
                        self.scaler.scale(loss).backward()
                    else:
                        loss.backward()
                else:
                    logits_b, loss_raw, _ = self.model(inp_t, labels=lbl_t, label_smoothing=LABEL_SMOOTHING_TRAIN)
                    assert loss_raw is not None
                    loss = loss_raw / float(grad_accum)
                    with torch.no_grad():
                        raw_nll_sum += float(
                            F.cross_entropy(
                                logits_b.detach().float().view(-1, logits_b.size(-1)),
                                lbl_t.view(-1),
                                ignore_index=-100,
                            ).item()
                        )
                    loss.backward()

            if paused:
                self.optimizer.zero_grad(set_to_none=True)
                break

            if self.use_cuda and self.scaler.is_enabled():
                self.scaler.unscale_(self.optimizer)
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                self.scaler.step(self.optimizer)
                self.scaler.update()
            else:
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                self.optimizer.step()

            raw_nll = raw_nll_sum / float(grad_accum)
            self.step += 1
            self.tokens_seen += step_toks
            recent_losses.append(raw_nll)
            if len(recent_losses) > 20:
                recent_losses.pop(0)
            self.loss_current = round(sum(recent_losses) / len(recent_losses), 4)

            if self._pause_event.is_set():
                paused = True
                break

            # Cold NVML Thermostat (`>= 58 °C` micro-pause cooling)
            if (local_i % 4 == 0) or (temp_override_c is not None):
                last_temp_c = temp_override_c if temp_override_c is not None else self.query_gpu_temp_c()
            cooling_active = False
            if last_temp_c is not None and float(last_temp_c) >= THERMOSTAT_THRESHOLD_C:
                cooling_active = True
                thermostat_pauses += 1
                cool_s = min(0.12, 0.035 + max(0.0, float(last_temp_c) - THERMOSTAT_THRESHOLD_C) * 0.012)
                t_cool_end = time.perf_counter() + cool_s
                while time.perf_counter() < t_cool_end:
                    if self._pause_event.is_set():
                        paused = True
                        break
                    time.sleep(0.012)
                if paused:
                    break

            # Stratified Validation Split (`10%`) & Smart Overfit Guard Auto-Stop every 80 steps
            if (local_i + 1) % VAL_CHECK_INTERVAL_STEPS == 0:
                train_eval = self.evaluate_loss(train_pairs, max_items=160)
                val_eval = self.evaluate_loss(val_pairs, max_items=160)
                self.loss_current = train_eval
                self.val_loss_current = val_eval
                if val_eval < self.best_val_loss - 0.004:
                    self.best_val_loss = val_eval
                    self.val_stall_streak = 0
                else:
                    self.val_stall_streak += 1

                if self.step >= 720 and (
                    (train_eval <= 0.06 and self.val_stall_streak >= 2)
                    or (train_eval <= 0.025 and self.val_stall_streak >= 1)
                ):
                    auto_stopped = True
                    self.auto_stopped_overfit_guard = True
                    if on_progress is not None:
                        on_progress(
                            {
                                "step": self.step,
                                "loss": self.loss_current,
                                "val_loss": self.val_loss_current,
                                "loss_initial": self.loss_initial,
                                "lr": round(cur_lr, 7),
                                "tokens_seen": self.tokens_seen,
                                "gpu_temp_c": last_temp_c,
                                "vram_mib": self.refresh_vram_mib(),
                                "thermostat_cooling": cooling_active,
                                "auto_stopped_overfit_guard": True,
                            }
                        )
                    break

            if self.step in milestone_set and (local_i + 1) < target_steps:
                eval_l = self.evaluate_loss(train_pairs, max_items=160)
                val_l = self.evaluate_loss(val_pairs, max_items=160)
                self.loss_current = eval_l
                self.val_loss_current = val_l
                d_entry = self._capture_diary_entry(
                    label=f"Шаг {self.step} · Взросление",
                    probes=probes,
                    loss_val=eval_l,
                    val_loss=val_l,
                    random_babble=False,
                )
                self._save_weights_and_manifest(save_milestone=True, diary_entry=d_entry)

            if on_progress is not None and ((local_i + 1) % 25 == 0 or (local_i + 1) == target_steps):
                on_progress(
                    {
                        "step": self.step,
                        "loss": self.loss_current,
                        "val_loss": self.val_loss_current,
                        "loss_initial": self.loss_initial,
                        "lr": round(cur_lr, 7),
                        "tokens_seen": self.tokens_seen,
                        "gpu_temp_c": last_temp_c,
                        "vram_mib": self.refresh_vram_mib(),
                        "thermostat_cooling": cooling_active,
                        "auto_stopped_overfit_guard": auto_stopped,
                    }
                )

        elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 1)
        steps_done = self.step - start_step
        if paused:
            if self.use_cuda:
                try:
                    torch.cuda.synchronize()
                except Exception:
                    pass
            self._gpu_paused_event.set()
            w_sha = self._save_weights_and_manifest(save_milestone=False, diary_entry=None)
        else:
            if not auto_stopped:
                self.loss_current = self.evaluate_loss(train_pairs, max_items=160)
                self.val_loss_current = self.evaluate_loss(val_pairs, max_items=160)
                if steps_done >= VAL_CHECK_INTERVAL_STEPS and (steps_done % VAL_CHECK_INTERVAL_STEPS) != 0:
                    if self.val_loss_current < self.best_val_loss - 0.004:
                        self.best_val_loss = self.val_loss_current
                        self.val_stall_streak = 0
                    else:
                        self.val_stall_streak += 1
                    if self.step >= 720 and (
                        (self.loss_current <= 0.06 and self.val_stall_streak >= 2)
                        or (self.loss_current <= 0.025 and self.val_stall_streak >= 1)
                    ):
                        auto_stopped = True
                        self.auto_stopped_overfit_guard = True
            final_label = (
                f"Шаг {self.step} · Усвоено без зубрёжки (Auto-Stop)"
                if auto_stopped
                else f"Шаг {self.step} · Обученная речь"
            )
            final_diary = self._capture_diary_entry(
                label=final_label,
                probes=probes,
                loss_val=self.loss_current,
                val_loss=self.val_loss_current,
                random_babble=False,
            )
            w_sha = self._save_weights_and_manifest(save_milestone=True, diary_entry=final_diary)

        return {
            "paused": paused,
            "auto_stopped_overfit_guard": bool(auto_stopped or self.auto_stopped_overfit_guard),
            "steps_done": steps_done,
            "step": self.step,
            "tokens_seen": self.tokens_seen,
            "loss_initial": self.loss_initial,
            "loss_current": self.loss_current,
            "val_loss_initial": self.val_loss_initial,
            "val_loss_current": self.val_loss_current,
            "best_val_loss": round(float(self.best_val_loss), 4),
            "val_stall_streak": self.val_stall_streak,
            "lr": round(cur_lr, 7),
            "thermostat_pauses": thermostat_pauses,
            "gpu_temp_c": last_temp_c,
            "vram_mib": self.refresh_vram_mib(),
            "elapsed_ms": elapsed_ms,
            "weights_sha256": w_sha,
        }

    def close(self) -> None:
        self._cancel_event.set()
        self._pause_event.set()
        self.optimizer = None
        self.model = None
        if self.use_cuda:
            try:
                gc.collect()
                torch.cuda.empty_cache()
            except Exception:
                pass
        self.vram_mib = 0.0
        self.nvml.shutdown()


# ---------------------------------------------------------------------------
# Main JSON-Lines Sidecar Loop (`--mode train` & `--mode infer`)
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="SkynetVS Skynet-Seed PyTorch sidecar daemon")
    parser.add_argument("--mode", choices=("train", "infer"), default="infer")
    parser.add_argument("--backend", type=str, default="own_seed")
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--seed-dir", type=Path, default=None)
    parser.add_argument("--model-path", type=str, default="")
    parser.add_argument("--model-label", type=str, default="")
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--parent-pid", type=int, default=0)
    parser.add_argument("--idle-exit-sec", type=float, default=1200.0)
    parser.add_argument("--n-ctx", type=int, default=320)
    args = parser.parse_args()

    out_lock = threading.Lock()
    stop_all = threading.Event()
    engine_lock = threading.Lock()
    state_lock = threading.Lock()
    active_req_id = [""]
    active_worker: list[threading.Thread | None] = [None]

    def _on_parent_gone() -> None:
        stop_all.set()
        os._exit(0)

    _start_parent_watchdog(int(args.parent_pid), _on_parent_gone)

    weights_ovr: Path | None = None
    if args.seed_dir is not None:
        seed_dir = Path(args.seed_dir)
        if args.model_path:
            mp = Path(args.model_path)
            if mp.is_file():
                weights_ovr = mp
    elif args.model_path:
        mp = Path(args.model_path)
        if mp.is_dir():
            seed_dir = mp
        else:
            seed_dir = mp.parent
            weights_ovr = mp
    else:
        _emit(out_lock, {"event": "fatal", "backend": "own_seed", "error": "missing_seed_dir"})
        return 2

    idle_exit_box = [max(0.0, float(args.idle_exit_sec))]
    last_activity = [time.monotonic()]
    busy_flag = [False]

    t_load0 = time.perf_counter()
    try:
        engine = _SeedRuntimeEngine(
            seed_dir=seed_dir,
            mode=args.mode,
            device_pref=args.device,
            weights_override=weights_ovr,
        )
        if args.mode == "infer" and engine.model is None:
            engine.load_existing(weights_override=weights_ovr)
        if args.model_label:
            engine.model_label = str(args.model_label).strip() or engine.model_label
    except Exception as exc:
        _emit(
            out_lock,
            {
                "event": "fatal",
                "backend": "own_seed",
                "error": f"{type(exc).__name__}: {exc}",
            },
        )
        return 2

    load_ms = round((time.perf_counter() - t_load0) * 1000.0, 1)

    def _idle_watcher() -> None:
        while not stop_all.is_set():
            time.sleep(1.0)
            with state_lock:
                lim = idle_exit_box[0]
                busy = busy_flag[0]
                idle_for = time.monotonic() - last_activity[0]
            if lim > 0.0 and (not busy) and idle_for >= lim:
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
                                "backend": "own_seed",
                                "reason": "idle_timeout",
                                "vram_mib": 0.0,
                            },
                        )
                        os._exit(0)
                    finally:
                        engine_lock.release()

    threading.Thread(target=_idle_watcher, name="seed-idle-watch", daemon=True).start()

    _emit(
        out_lock,
        {
            "event": "ready",
            "mode": args.mode,
            "backend": "own_seed",
            "device": str(engine.device),
            "model_name": engine.model_label,
            "n_ctx": engine.cfg.max_seq_len,
            "vocab_size": engine.cfg.vocab_size,
            "pid": os.getpid(),
            "step": engine.step,
            "load_ms": load_ms,
            "idle_exit_sec": idle_exit_box[0],
            "vram_mib": engine.vram_mib,
            "gpu_temp_c": engine.query_gpu_temp_c(),
            "ram_ws_before_mib": engine.ram_ws_before_mib,
            "ram_ws_after_mib": engine.ram_ws_after_mib,
        },
    )

    def _run_generate_job(req_id: str, req: dict) -> None:
        try:
            with engine_lock:
                user_prompt = str(req.get("prompt") or "")
                max_tokens = min(140, max(24, int(req.get("max_tokens") or 96)))
                raw_temp = float(req.get("temperature", 0.0))
                eff_temp = 0.0 if raw_temp >= 0.35 else max(0.0, min(raw_temp, 0.10))
                voice_gender = str(req.get("voice_gender") or "")
                res = engine.generate_one(
                    user_prompt,
                    max_new_tokens=max_tokens,
                    temperature=eff_temp,
                    top_p=float(req.get("top_p", 0.80)),
                    repeat_penalty=float(req.get("repeat_penalty", 1.03)),
                    no_repeat_ngram_size=int(req.get("no_repeat_ngram_size", 6)),
                    voice_gender=voice_gender,
                    on_delta=lambda txt: _emit(out_lock, {"event": "delta", "id": req_id, "text": txt}),
                    on_intent=lambda it: _emit(out_lock, {"event": "intent", "id": req_id, "intent": it}),
                )
                evt_name = "cancelled" if res["cancelled"] else "done"
                _emit(
                    out_lock,
                    {
                        "event": evt_name,
                        "id": req_id,
                        "backend": "own_seed",
                        "model_name": engine.model_label,
                        "text": res["text"],
                        "predicted_intent": res["predicted_intent"],
                        "calc_used": bool(res.get("calc_used", False)),
                        "thinking": "",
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
                    "backend": "own_seed",
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )
        finally:
            engine._gpu_paused_event.set()
            with state_lock:
                busy_flag[0] = False
                if active_req_id[0] == req_id:
                    active_req_id[0] = ""
                last_activity[0] = time.monotonic()

    def _run_train_job(req_id: str, req: dict) -> None:
        try:
            with engine_lock:
                res = engine.train_steps(
                    steps=int(req.get("steps") or 320),
                    batch_size=int(req.get("batch_size") or 24),
                    lr=float(req.get("lr") or 6e-4),
                    diary_milestones=req.get("diary_milestones") if isinstance(req.get("diary_milestones"), list) else None,
                    temp_override_c=float(req["temp_override_c"]) if req.get("temp_override_c") is not None else None,
                    on_progress=lambda p: _emit(out_lock, {"event": "train_progress", "id": req_id, **p}),
                )
                _emit(
                    out_lock,
                    {
                        "event": "train_paused" if res["paused"] else "train_done",
                        "id": req_id,
                        **res,
                    },
                )
        except Exception as exc:
            _emit(
                out_lock,
                {
                    "event": "error",
                    "id": req_id,
                    "backend": "own_seed",
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )
        finally:
            engine._gpu_paused_event.set()
            with state_lock:
                busy_flag[0] = False
                if active_req_id[0] == req_id:
                    active_req_id[0] = ""
                last_activity[0] = time.monotonic()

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
                        "backend": "own_seed",
                        "device": str(engine.device),
                        "model_name": engine.model_label,
                        "pid": os.getpid(),
                        "step": engine.step,
                        "gpu_temp_c": engine.query_gpu_temp_c(),
                        "vram_mib": engine.refresh_vram_mib(),
                    },
                )
            elif cmd == "status":
                with state_lock:
                    idle_now = round(max(0.0, time.monotonic() - last_activity[0]), 2)
                    cur_lim = idle_exit_box[0]
                    is_busy = busy_flag[0]
                _emit(
                    out_lock,
                    {
                        "event": "status",
                        "id": req_id,
                        "backend": "own_seed",
                        "device": str(engine.device),
                        "model_name": engine.model_label,
                        "n_ctx": engine.cfg.max_seq_len,
                        "vocab_size": engine.cfg.vocab_size,
                        "pid": os.getpid(),
                        "busy": is_busy,
                        "step": engine.step,
                        "tokens_seen": engine.tokens_seen,
                        "loss_initial": engine.loss_initial,
                        "loss_current": engine.loss_current,
                        "val_loss_initial": engine.val_loss_initial,
                        "val_loss_current": engine.val_loss_current,
                        "auto_stopped_overfit_guard": engine.auto_stopped_overfit_guard,
                        "idle_sec": idle_now,
                        "idle_exit_sec": cur_lim,
                        "gpu_temp_c": engine.query_gpu_temp_c(),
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
                _emit(out_lock, {"event": "idle_updated", "id": req_id, "backend": "own_seed", "idle_sec": new_sec})
            elif cmd == "init_from_scratch":
                prev_t = active_worker[0]
                if prev_t is not None and prev_t.is_alive():
                    engine._pause_event.set()
                    engine._cancel_event.set()
                    prev_t.join(timeout=1.5)
                try:
                    with engine_lock:
                        res = engine.init_from_scratch(random_seed=int(req.get("seed") or 20261230))
                    with state_lock:
                        last_activity[0] = time.monotonic()
                    _emit(out_lock, {"event": "inited", "id": req_id, **res})
                except Exception as exc:
                    _emit(out_lock, {"event": "error", "id": req_id, "error": f"{type(exc).__name__}: {exc}"})
            elif cmd == "train_steps":
                prev_t = active_worker[0]
                if prev_t is not None and prev_t.is_alive():
                    engine._pause_event.set()
                    prev_t.join(timeout=1.5)
                engine._gpu_paused_event.clear()
                with state_lock:
                    busy_flag[0] = True
                    active_req_id[0] = req_id
                    last_activity[0] = time.monotonic()
                wt = threading.Thread(target=_run_train_job, args=(req_id, req), name="seed-train", daemon=True)
                active_worker[0] = wt
                wt.start()
            elif cmd == "pause":
                t_p0 = time.perf_counter()
                engine._pause_event.set()
                wt = active_worker[0]
                if wt is not None and wt.is_alive():
                    engine._gpu_paused_event.wait(timeout=1.2)
                pause_ms = round((time.perf_counter() - t_p0) * 1000.0, 1)
                _emit(
                    out_lock,
                    {
                        "event": "pause_ack",
                        "id": req_id,
                        "pause_ms": pause_ms,
                        "step": engine.step,
                        "loss_current": engine.loss_current,
                        "val_loss_current": engine.val_loss_current,
                    },
                )
            elif cmd == "cancel":
                engine._cancel_event.set()
                engine._pause_event.set()
                _emit(out_lock, {"event": "cancel_ack", "id": req_id})
            elif cmd == "generate":
                prev_t = active_worker[0]
                if prev_t is not None and prev_t.is_alive():
                    engine._cancel_event.set()
                    engine._pause_event.set()
                    prev_t.join(timeout=1.5)
                with state_lock:
                    busy_flag[0] = True
                    active_req_id[0] = req_id
                    last_activity[0] = time.monotonic()
                wt = threading.Thread(target=_run_generate_job, args=(req_id, req), name="seed-gen", daemon=True)
                active_worker[0] = wt
                wt.start()
            elif cmd == "park":
                stop_all.set()
                engine._pause_event.set()
                engine._cancel_event.set()
                wt = active_worker[0]
                if wt is not None and wt.is_alive():
                    wt.join(timeout=1.5)
                with engine_lock:
                    engine.close()
                    _emit(out_lock, {"event": "parked", "id": req_id, "backend": "own_seed", "vram_mib": 0.0})
                return 0
            elif cmd == "shutdown":
                stop_all.set()
                engine._pause_event.set()
                engine._cancel_event.set()
                wt = active_worker[0]
                if wt is not None and wt.is_alive():
                    wt.join(timeout=1.5)
                with engine_lock:
                    engine.close()
                    _emit(out_lock, {"event": "bye", "id": req_id, "backend": "own_seed", "vram_mib": 0.0})
                return 0
            else:
                _emit(out_lock, {"event": "error", "id": req_id, "error": f"unknown_cmd: {cmd}"})
    finally:
        stop_all.set()
        engine._pause_event.set()
        engine._cancel_event.set()
        wt = active_worker[0]
        if wt is not None and wt.is_alive():
            wt.join(timeout=1.0)
        try:
            engine.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
