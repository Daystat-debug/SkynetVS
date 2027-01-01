"""Headless local PyTorch CUDA/CPU sidecar daemon for `Skynet-Seed` (`v0.1`, `v0.2` & `v0.3`, Trainer & Inference).

Protocol: stdin/stdout JSON-lines (UTF-8), zero TCP ports, zero console windows, 100% offline.
Launched strictly in-process under native `SkynetVSEngine.exe --role core` (`0` child `python.exe`).

Architecture (`SkynetSeedTransformerV1`, Stage 0..3, `SkynetVS-Own`, trained 100% from random scratch):
  - `RMSNorm` + `RoPE` + `Grouped-Query Attention (GQA)` + `SwiGLU` FFN + tied embeddings + `Dropout (0.08 in train, 0.0 in eval)`;
  - Default `Skynet-Seed v0.3` config: `vocab_size=16384` (100% backwards-compatible with `v0.2` `12288/8192` and `v0.1` `4096` checkpoints),
    `d_model=576, n_layers=10, n_heads=9, n_kv_heads=3, d_ff=1536, max_seq_len=384, dropout=0.08` (`~44.84M` params);
  - Two-phase curriculum training: Phase 1 Russian Language & World Pre-training (full Causal LM loss, `0` `-100` mask) +
    Phase 2 Cognitive SFT with 15% Pre-training replay and honest stratified `SFT val_loss` Auto-Stop;
  - Chain-of-thought `<|think|>...<|/think|>` hidden from visible UI & TTS (`thinking` field preserved), dynamic `byte_token_offset`;
  - Multi-Word Negative Constraint Masking (`-1e9` on forbidden Russian root stems + consonant alternations),
    Confidence / Lexical OOV Shield (blocks mid-word digit+Cyrillic glue and OOV word mutants),
    and strict format / word-limit post-verification;
  - Innate Neuro-Symbolic Reflex `<|calc|>...<|/calc|>` (`ast.parse`, `0` `eval()`, arithmetic, story math, mass comparison,
    process duration & capacity batching `ceil(N/C) * T`, weekday modular shifts `0..6`, transitive chains) and dual-gender persona;
  - Triple Armor against `CUDA device-side assert` on `step_000000.pt` (device index clamp + milestone purge + auto-heal);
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
import shutil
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
THINK_OPEN_TOKEN = "<|think|>"
THINK_CLOSE_TOKEN = "<|/think|>"
_CALC_BLOCK_STRIP_RE = _re.compile(r"<\|calc\|>[\s\S]*?<\|/calc\|>")
_THINK_BLOCK_EXTRACT_RE = _re.compile(r"<\|think\|>([\s\S]*?)<\|/think\|>")
_THINK_PREFIX_SPLIT_RE = _re.compile(r"^<\|think\|>([\s\S]{2,420}?)<\|/think\|>\s*([\s\S]+)$")


@dataclass(frozen=True)
class _RuntimeMathCalc:
    ok: bool
    expr_str: str
    result_str: str
    russian_summary: str
    error: str = ""
    kind: str = "arith"
    sub_results: tuple[str, ...] = ()
    mat1: str = ""
    mat2: str = ""

    def format_calc_tag(self) -> str:
        if not self.ok:
            return f"{CALC_OPEN_TOKEN}{self.expr_str} = {self.error or 'error'}{CALC_CLOSE_TOKEN}"
        return f"{CALC_OPEN_TOKEN}{self.expr_str} = {self.result_str}{CALC_CLOSE_TOKEN}"


_RU_NUM_UNITS: dict[str, int] = {
    "ноль": 0, "нуль": 0, "нуля": 0, "ноля": 0, "нулю": 0,
    "один": 1, "одна": 1, "одно": 1, "одну": 1, "одного": 1, "одной": 1, "одному": 1, "одним": 1, "единица": 1, "единицы": 1,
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
    r"проводник\w*|телеграм\w*|терминал\w*|"
    r"(?:очист\w*|откро\w*|покаж\w*|провер\w*|удал\w+\s+из|восстанов\w+\s+из)\s+корзин\w*|"
    r"скриншот\w*|запис\w+\s+экран\w*|"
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

    mass_res = _solve_mass_comparison_runtime(norm)
    if mass_res is not None:
        return mass_res

    story_res = _solve_story_arithmetic_runtime(norm)
    if story_res is not None:
        return story_res

    proc_res = _solve_process_duration_runtime(norm)
    if proc_res is not None:
        return proc_res

    return None


def _decline_ru_batch_rt(n: int) -> str:
    n_abs = abs(int(n))
    m100 = n_abs % 100
    m10 = n_abs % 10
    if 11 <= m100 <= 14:
        return "партий"
    if m10 == 1:
        return "партия"
    if 2 <= m10 <= 4:
        return "партии"
    return "партий"


def _decline_ru_pass_rt(n: int) -> str:
    n_abs = abs(int(n))
    m100 = n_abs % 100
    m10 = n_abs % 10
    if 11 <= m100 <= 14:
        return "заходов"
    if m10 == 1:
        return "заход"
    if 2 <= m10 <= 4:
        return "захода"
    return "заходов"


_PROCESS_ASK_Q_RT_RE = _re.compile(
    r"(?i)\b(?:за\s+сколько\s+(?:минут\w*|час\w*|секунд\w*|времен\w*)|"
    r"сколько\s+(?:минут\w*|час\w*|секунд\w*|времен\w*)|как\s+долго)\b"
)
_PROCESS_SEQ_MARKER_RT_RE = _re.compile(
    r"(?i)\b(?:по\s+очеред\w*|по\s+одно(?:му|й)\b|последовательно|подряд|друг\s+за\s+другом|"
    r"один\s+за\s+другим|одна\s+за\s+другой)\b"
)
_PROCESS_PARALLEL_CUE_RT_RE = _re.compile(
    r"(?i)\b(?:вар(?:итс|ятс|ить|иться)\w*|свар(?:итс|ятс)\w*|кип(?:ит|ят)\w*|"
    r"сохн(?:ет|ут)\w*|высохн(?:ет|ут)\w*|высыха\w*|суш(?:итс|атс)\w*|"
    r"печ(?:етс|утс)\w*|пек(?:утс)\w*|испеч\w*|испек\w*|выпека\w*|пропека\w*|"
    r"жар(?:итс|ятс)\w*|пожар\w*|поджар\w*|обжар\w*|туш(?:итс|атс)\w*|запека\w*|"
    r"готов(?:итс|ятс)\w*|приготов\w*|разогрева\w*|греет\w*|"
    r"заряжа\w*|заряд(?:итс|ятс)\w*|стира\w*|постира\w*|"
    r"остыва\w*|остын\w*|замерза\w*|замерзн\w*|охлажда\w*|нагрева\w*|прогрева\w*|"
    r"тает|тают|раста\w*|мокнут|промока\w*|"
    r"(?:оркестр\w*|музыкант\w*|скрипач\w*|пианист\w*|хорист\w*|певц\w*)\b[^?]{0,40}\b(?:игра\w*|исполня\w*|сыгра\w*|поют|споют)|"
    r"(?:путник\w*|турист\w*|пешеход\w*|велосипедист\w*)\b[^?]{0,40}\b(?:идут|проход\w*|пройд\w*|едут|проед\w*)|"
    r"одновременно|вместе\s+в\s+одной|в\s+одной\s+(?:кастрюл\w*|духовк\w*|печ\w*)|"
    r"на\s+одн(?:ой|ом)\s+(?:веревк\w*|противн\w*|сковород\w*))\b"
)
_PROCESS_CAPACITY_PATS_RT: tuple[_re.Pattern[str], ...] = (
    _re.compile(
        r"(?i)\b(?:помеща\w*|вмеща\w*|влеза\w*|убира\w*|вход(?:ит|ят)|укладыва\w*|"
        r"рассчитан(?:[аоы]|н[а-яё]+)?(?:\s+(?:не\s+более|не\s+больше|максимум|строго|только|всего|лишь|ровно))?\s+на|"
        r"загружа\w*|берет|берёт)\s+"
        r"(?:(?:не\s+более|не\s+больше|максимум|строго|только|всего|лишь|ровно|до)\s+)?"
        r"(?:по\s+)?(?P<cap>\d+)(?:\s+(?:[а-яё]+\s+){0,2}?(?:за\s+(?:1\s+)?раз|одновременно|в\s+(?:1\s+)?парти\w*|в\s+(?:1\s+)?заход\w*|в\s+(?:1\s+)?закладк\w*|за\s+(?:1\s+)?цикл\w*))?"
    ),
    _re.compile(
        r"(?i)\b(?:максимум|не\s+более|не\s+больше|строго|только|всего|лишь)\s+"
        r"(?:по\s+)?(?P<cap>\d+)\s+(?:[а-яё]+\s+){0,2}?"
        r"(?:за\s+(?:1\s+)?раз|одновременно|в\s+(?:1\s+)?парти\w*|в\s+(?:1\s+)?заход\w*|в\s+(?:1\s+)?закладк\w*|за\s+(?:1\s+)?цикл\w*)"
    ),
    _re.compile(
        r"(?i)\bпо\s+(?P<cap>\d+)\s+(?:[а-яё]+\s+){0,2}?"
        r"(?:за\s+(?:1\s+)?раз|одновременно|в\s+(?:1\s+)?парти\w*|в\s+(?:1\s+)?заход\w*)"
    ),
    _re.compile(r"(?i)\b(?:строго|только|всего|лишь)\s+по\s+(?P<cap>\d+)\b"),
)
_PROCESS_ONE_CONTAINER_NOISE_RT_RE = _re.compile(
    r"(?i)\b(?:за\s+1\s+раз|в\s+1\s+(?:парти\w*|заход\w*|закладк\w*|кастрюл\w*|духовк\w*|печ\w*|цикл\w*|турк\w*|ковш\w*|форм\w*|загрузк\w*)|"
    r"на\s+1\s+(?:сковород\w*|противн\w*|веревк\w*|сушилк\w*|комфорк\w*|конфорк\w*)|"
    r"за\s+1\s+цикл\w*|в\s+этой\s+же\s+1\s+[а-яё]+)\b"
)


def _extract_capacity_limit_rt(low_text: str) -> tuple[int, int, int] | None:
    for pat in _PROCESS_CAPACITY_PATS_RT:
        m = pat.search(low_text)
        if m:
            cap_v = int(m.group("cap"))
            if 1 <= cap_v <= 10_000:
                return (cap_v, m.start(), m.end())
    return None


def _process_verb_plural_rt(low_text: str) -> str:
    if _re.search(r"\b(?:вар(?:итс|ятс|ить|иться)\w*|свар(?:итс|ятс)\w*)\b", low_text):
        return "варятся"
    if _re.search(r"\b(?:жар(?:итс|ятс)\w*|поджар\w*|обжар\w*|пожар\w*)\b", low_text):
        return "жарятся"
    if _re.search(r"\b(?:печ(?:етс|утс)\w*|пек(?:утс)\w*|выпека\w*|запека\w*|испеч\w*|испек\w*)\b", low_text):
        return "пекутся"
    if _re.search(r"\b(?:сохн(?:ет|ут)\w*|высохн(?:ет|ут)\w*|суш(?:итс|атс)\w*)\b", low_text):
        return "сохнут"
    if _re.search(r"\b(?:заряжа\w*|заряд(?:итс|ятс)\w*)\b", low_text):
        return "заряжаются"
    if _re.search(r"\b(?:стира\w*|постира\w*)\b", low_text):
        return "стираются"
    return "обрабатываются"


def _solve_process_duration_runtime(norm_text: str) -> _RuntimeMathCalc | None:
    low_raw = _replace_ru_num_spans(str(norm_text or "")).lower().replace("ё", "е")
    if any(k in low_raw for k in ("таймер", "будильн", "напомн", "засек", "засечь")):
        return None
    m_q = _PROCESS_ASK_Q_RT_RE.search(low_raw)
    if not m_q or m_q.start() < 8:
        return None

    cap_hit = _extract_capacity_limit_rt(low_raw)
    cap_val: int | None = cap_hit[0] if cap_hit is not None else None
    if cap_hit is not None:
        low_clean = low_raw[: cap_hit[1]] + (" " * (cap_hit[2] - cap_hit[1])) + low_raw[cap_hit[2] :]
    else:
        low_clean = low_raw

    premise_full = low_raw[: m_q.start()]
    premise_clean = _PROCESS_ONE_CONTAINER_NOISE_RT_RE.sub(" ", low_clean[: m_q.start()])
    ask_clean = _PROCESS_ONE_CONTAINER_NOISE_RT_RE.sub(" ", low_clean[m_q.start() :])

    m_dur = _re.search(r"\b(\d+(?:\.\d+)?)\s*(секунд\w*|сек\b|минут\w*|мин\b|час\w*)\b", premise_full)
    if not m_dur:
        return None
    t_val = float(m_dur.group(1))
    if t_val <= 0:
        return None
    u_raw = m_dur.group(2)
    u_kind = "sec" if u_raw.startswith("сек") else ("min" if u_raw.startswith("мин") else "hour")

    m_dur_clean = _re.search(r"\b(\d+(?:\.\d+)?)\s*(секунд\w*|сек\b|минут\w*|мин\b|час\w*)\b", premise_clean)
    prem_without_dur = (
        (premise_clean[: m_dur_clean.start()] + " " + premise_clean[m_dur_clean.end() :])
        if m_dur_clean is not None
        else premise_clean
    )
    n1_nums = [int(float(x)) for x in _re.findall(r"\b\d+(?:\.\d+)?\b", prem_without_dur)]
    n2_nums = [int(float(x)) for x in _re.findall(r"\b\d+(?:\.\d+)?\b", ask_clean)]
    if not n2_nums:
        return None
    n1 = n1_nums[0] if n1_nums else 1
    n2 = n2_nums[0]
    if n1 <= 0 or n2 <= 0:
        return None

    t_s = _fmt_num(t_val)
    if cap_val is not None and (n1 == 1 or n1 == cap_val):
        if cap_val < n2:
            batches = math.ceil(n2 / cap_val)
            tot = batches * t_val
            res_s = _fmt_num(tot)
            u_acc = _decline_ru_unit(int(round(tot)), u_kind)
            expr = f"{batches} * {t_s}"
            verb_pl = _process_verb_plural_rt(low_raw)
            if cap_val == 1:
                pass_w = _decline_ru_pass_rt(n2)
                summary = (
                    f"Из-за вместимости строго по 1 за раз предметы {verb_pl} последовательно в {n2} {pass_w}: "
                    f"{n2} × {t_s} = {res_s} {u_acc}."
                )
            else:
                batch_w = _decline_ru_batch_rt(batches)
                summary = (
                    f"При вместимости по {cap_val} за раз для {n2} штук потребуется {batches} {batch_w}, "
                    f"поэтому общее время составит {batches} × {t_s} = {res_s} {u_acc}."
                )
            return _RuntimeMathCalc(
                True,
                expr,
                res_s,
                summary,
                kind="process_capacity_batches",
                sub_results=(str(batches), str(cap_val), str(n2)),
            )
        u_acc = _decline_ru_unit(int(round(t_val)), u_kind)
        expr = f"{t_s} * 1"
        summary = (
            f"Тоже {t_s} {u_acc}: при вместимости до {cap_val} за раз все {n2} помещаются сразу в 1 общую закладку, "
            f"поэтому время не умножается и составляет те же {t_s} {u_acc}."
        )
        return _RuntimeMathCalc(
            True,
            expr,
            t_s,
            summary,
            kind="process_parallel",
            sub_results=(str(int(round(t_val * n2))), str(cap_val), str(n2)),
        )

    is_seq = bool(_PROCESS_SEQ_MARKER_RT_RE.search(low_raw))
    is_parallel = bool(_PROCESS_PARALLEL_CUE_RT_RE.search(low_raw))
    if is_seq and n1 == 1:
        tot = t_val * n2
        res_s = _fmt_num(tot)
        u_acc = _decline_ru_unit(int(round(tot)), u_kind)
        expr = f"{t_s} * {n2}"
        summary = f"При последовательном выполнении по очереди время умножается: {t_s} × {n2} = {res_s} {u_acc}."
        return _RuntimeMathCalc(True, expr, res_s, summary, kind="process_sequential", sub_results=(str(n2),))
    if is_parallel and not is_seq:
        u_acc = _decline_ru_unit(int(round(t_val)), u_kind)
        expr = f"{t_s} * 1"
        summary = (
            f"Тоже {t_s} {u_acc}: процесс идёт одновременно в общих условиях, "
            f"поэтому общее время не умножается на количество {n2} и составляет те же {t_s} {u_acc}."
        )
        return _RuntimeMathCalc(
            True,
            expr,
            t_s,
            summary,
            kind="process_parallel",
            sub_results=(str(int(round(t_val * n2))),),
        )
    return None


_MASS_UNIT_GRAMS_RT: dict[str, tuple[float, str]] = {
    "г": (1.0, "г"), "гр": (1.0, "г"), "грамм": (1.0, "г"), "грамма": (1.0, "г"), "граммов": (1.0, "г"),
    "кг": (1_000.0, "кг"), "килограмм": (1_000.0, "кг"), "килограмма": (1_000.0, "кг"), "килограммов": (1_000.0, "кг"),
    "центнер": (100_000.0, "ц"), "центнера": (100_000.0, "ц"), "центнеров": (100_000.0, "ц"),
    "т": (1_000_000.0, "т"), "тонна": (1_000_000.0, "т"), "тонны": (1_000_000.0, "т"), "тонн": (1_000_000.0, "т"),
}
_MASS_CMP_RT_RE = _re.compile(
    r"(?i)\bчто\s+(?:тяжелее|легче|весит\s+больше|весит\s+меньше|больше\s+весит)\b[^?]{0,30}?"
    r"(?:(?P<n1>\d+(?:\.\d+)?)\s*)?(?P<u1>килограмм\w*|кг|грамм\w*|гр|центнер\w*|тонн\w*)\s+(?P<m1>[а-яё]+(?:\s+[а-яё]+)?)"
    r"\s+или\s+"
    r"(?:(?P<n2>\d+(?:\.\d+)?)\s*)?(?P<u2>килограмм\w*|кг|грамм\w*|гр|центнер\w*|тонн\w*)\s+(?P<m2>[а-яё]+(?:\s+[а-яё]+)?)"
)


def _solve_mass_comparison_runtime(norm_text: str) -> _RuntimeMathCalc | None:
    low = norm_text.lower().replace("ё", "е")
    m = _MASS_CMP_RT_RE.search(low)
    if not m:
        return None
    u1_info = _MASS_UNIT_GRAMS_RT.get(m.group("u1").lower())
    u2_info = _MASS_UNIT_GRAMS_RT.get(m.group("u2").lower())
    if u1_info is None or u2_info is None:
        return None
    n1_s = m.group("n1") or "1"
    n2_s = m.group("n2") or "1"
    g1 = float(n1_s) * u1_info[0]
    g2 = float(n2_s) * u2_info[0]
    m1_s = m.group("m1").strip(" .,!?;:—–-")
    m2_s = m.group("m2").strip(" .,!?;:—–-")
    ask_lighter = bool(_re.search(r"\b(?:легче|весит\s+меньше)\b", low))
    if abs(g1 - g2) < 1e-6:
        disp_n1 = _fmt_num(float(n1_s))
        disp_n2 = _fmt_num(float(n2_s))
        summary = (
            f"Они весят совершенно одинаково — ровно по {disp_n1} {u1_info[1]}: "
            f"масса {disp_n1} {u1_info[1]} {m1_s} равна массе {disp_n2} {u2_info[1]} {m2_s} независимо от плотности и объёма."
        )
        return _RuntimeMathCalc(True, f"{n1_s} - {n2_s}", disp_n1, summary, kind="mass_equal", mat1=m1_s, mat2=m2_s)
    if (g1 > g2 and not ask_lighter) or (g1 < g2 and ask_lighter):
        word = "легче" if ask_lighter else "тяжелее"
        win_n, lose_n = _fmt_num(float(n1_s)), _fmt_num(float(n2_s))
        summary = f"{win_n} {u1_info[1]} {m1_s} {word}, чем {lose_n} {u2_info[1]} {m2_s}."
        return _RuntimeMathCalc(True, f"{int(g1)} - {int(g2)}", win_n, summary, kind="mass_diff", mat1=m1_s, mat2=m2_s)
    word = "легче" if ask_lighter else "тяжелее"
    win_n, lose_n = _fmt_num(float(n2_s)), _fmt_num(float(n1_s))
    summary = f"{win_n} {u2_info[1]} {m2_s} {word}, чем {lose_n} {u1_info[1]} {m1_s}."
    return _RuntimeMathCalc(True, f"{int(g2)} - {int(g1)}", win_n, summary, kind="mass_diff", mat1=m2_s, mat2=m1_s)


_STORY_ASK_RT_RE = _re.compile(
    r"(?i)\bсколько\b(?:\s+(?P<noun>[а-яё]+))?[^?]{0,48}\b(?:стало|осталось|останется|теперь|оказалось|всего|сейчас)\b"
)
_STORY_INIT_CUE_RT_RE = _re.compile(
    r"(?i)\b(?:было|лежал\w*|стоял\w*|сидел\w*|висел\w*|росл\w*|ехал\w*|плыл\w*|жил\w*|находил\w*|имел\w*|хранил\w*|у\s+[а-яё]+|в\s+[а-яё]+|на\s+[а-яё]+)\b"
)
_STORY_SUB_CUE_RT_RE = _re.compile(
    r"(?i)\b(?:взял\w*|отдал\w*|съел\w*|убрал\w*|потратил\w*|продал\w*|улетел\w*|ушл\w*|ушел|ушла|ушли|"
    r"вышл\w*|вышел|вышла|упал\w*|подарил\w*|потерял\w*|сорвал\w*|выпил\w*|забрал\w*|разбил\w*|снял\w*|списал\w*|увез\w*|исписал\w*)\b"
)
_STORY_ADD_CUE_RT_RE = _re.compile(
    r"(?i)\b(?:положил\w*|поставил\w*|доложил\w*|подложил\w*|принес\w*|принёс\w*|купил\w*|докупил\w*|добавил\w*|прибавил\w*|"
    r"прилетел\w*|пришл\w*|пришел|пришла|вошл\w*|вошел|нашел|нашла|нашл\w*|привез\w*|привёз\w*|"
    r"досыпал\w*|налил\w*|долил\w*|посадил\w*|вернул\w*|собрал\w*|приобрел\w*|приобрёл\w*)\b"
)
_STORY_GAVE_VERB_RT_RE = _re.compile(r"(?i)\b(?:дал|дала|дали|дало)\b")
_STORY_ORDINAL_ONE_RT_RE = _re.compile(
    r"(?i)\b(?:втор(?:ой|ое|ую)|треть(?:ий|е|ю)|четверт(?:ый|ое|ую)|пят(?:ый|ое|ую)|последн(?:ий|ее|юю))\b"
    r"(?!\s+(?:мест\w*|дн\w*|день|час\w*|год\w*|раз\w*|класс\w*|этаж\w*|ряд\w*))"
)


def _classify_story_gave_polarity_rt(ctx: str, init_clause: str) -> str | None:
    m_g = _STORY_GAVE_VERB_RT_RE.search(ctx)
    if not m_g:
        return None
    if _re.search(r"\b(?:ему|ей|им|мне|нам)\b", ctx):
        return "add"
    m_own = _re.search(r"\bу\s+([а-яё]{3,})\b", init_clause)
    owner_stem = m_own.group(1)[:-1] if m_own else ""
    if owner_stem and len(owner_stem) >= 3 and _re.search(rf"\b{_re.escape(owner_stem)}[еу]\b", ctx):
        return "add"
    before_v = ctx[: m_g.start()]
    after_v = ctx[m_g.end() :]
    if (
        _re.search(r"\b(?:мама|папа|бабушка|дедушка|отец|мать|родители|учитель\w*|продавец)\b", before_v)
        and not (owner_stem and owner_stem in before_v)
        and not _re.search(r"\b(?:брату|сестре|другу|подруге|соседу|товарищу|коллеге)\b", after_v)
    ):
        return "add"
    return "sub"


def _solve_story_arithmetic_runtime(norm_text: str) -> _RuntimeMathCalc | None:
    low = norm_text.lower().replace("ё", "е")
    m_ask = _STORY_ASK_RT_RE.search(low)
    if not m_ask:
        return None
    premise = _STORY_ORDINAL_ONE_RT_RE.sub("1", low[: m_ask.start()])
    num_matches = list(_re.finditer(r"(?<![а-яa-z0-9_])\d+(?:\.\d+)?(?![а-яa-z0-9_])", premise))
    if len(num_matches) < 2 or len(num_matches) > 6:
        return None
    first_m = num_matches[0]
    init_before = premise[max(0, first_m.start() - 48) : first_m.start()]
    init_after = premise[first_m.end() : min(len(premise), first_m.end() + 24)]
    if not (_STORY_INIT_CUE_RT_RE.search(init_before) or _STORY_INIT_CUE_RT_RE.search(init_after)):
        return None
    init_clause = premise[: min(len(premise), first_m.end() + 28)]

    expr_parts: list[str] = [first_m.group(0)]
    running_vals: list[str] = []
    cur_acc = float(first_m.group(0))
    for idx in range(1, len(num_matches)):
        prev_m = num_matches[idx - 1]
        cur_m = num_matches[idx]
        next_start = num_matches[idx + 1].start() if (idx + 1) < len(num_matches) else len(premise)
        raw_between = premise[prev_m.end() : cur_m.start()]
        after_raw = premise[cur_m.end() : min(next_start, cur_m.end() + 26)]
        after_short = _re.split(
            r"[.,;!?]|\b(?:а\s+потом|затем|после|но|а\s+[а-яё]+\s+(?:принес|положил|поставил|доложил|взял|отдал|купил|съел|дал|дала))\b",
            after_raw,
        )[0]
        ctx_before = _re.split(r"[.!?;\n]|,\s*(?:а|но|затем|потом|после)\b|,", raw_between)[-1]
        ctx = f"{ctx_before} {after_short}"
        has_sub = bool(_STORY_SUB_CUE_RT_RE.search(ctx))
        has_add = bool(_STORY_ADD_CUE_RT_RE.search(ctx))
        if not has_sub and not has_add:
            gave_pol = _classify_story_gave_polarity_rt(ctx, init_clause)
            if gave_pol == "sub":
                has_sub = True
            elif gave_pol == "add":
                has_add = True
        if not has_sub and not has_add:
            ctx_before = _re.split(r"[.!?;\n]|,\s*(?:а|но|затем|потом|после)\b", raw_between)[-1]
            ctx = f"{ctx_before} {after_short}"
            has_sub = bool(_STORY_SUB_CUE_RT_RE.search(ctx))
            has_add = bool(_STORY_ADD_CUE_RT_RE.search(ctx))
            if not has_sub and not has_add:
                gave_pol = _classify_story_gave_polarity_rt(ctx, init_clause)
                if gave_pol == "sub":
                    has_sub = True
                elif gave_pol == "add":
                    has_add = True
        v_num = float(cur_m.group(0))
        if has_sub and not has_add:
            expr_parts.append(f"- {cur_m.group(0)}")
            cur_acc -= v_num
        elif has_add and not has_sub:
            expr_parts.append(f"+ {cur_m.group(0)}")
            cur_acc += v_num
        elif has_add and has_sub:
            sub_positions = [sm.end() for sm in _STORY_SUB_CUE_RT_RE.finditer(ctx_before)]
            add_positions = [am.end() for am in _STORY_ADD_CUE_RT_RE.finditer(ctx_before)]
            last_sub = max(sub_positions) if sub_positions else -1
            last_add = max(add_positions) if add_positions else -1
            if last_add >= last_sub:
                expr_parts.append(f"+ {cur_m.group(0)}")
                cur_acc += v_num
            else:
                expr_parts.append(f"- {cur_m.group(0)}")
                cur_acc -= v_num
        else:
            return None
        running_vals.append(_fmt_num(cur_acc))

    expr_str = " ".join(expr_parts)
    ev = _safe_eval_expr(expr_str)
    if not ev.ok:
        return None
    pretty_expr = expr_str.replace("- ", "− ")
    ask_span = m_ask.group(0).lower()
    res_verb = "осталось" if ("осталось" in ask_span or "останется" in ask_span) else "стало"
    return _RuntimeMathCalc(
        ok=True,
        expr_str=expr_str,
        result_str=ev.result_str,
        russian_summary=f"Последовательный расчёт: {pretty_expr} = {ev.result_str}. Итого {res_verb}: {ev.result_str}.",
        kind="story_math",
        sub_results=tuple(running_vals),
    )


_WEEKDAYS_NOM_RT: tuple[str, ...] = (
    "понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье",
)
_WEEKDAYS_STEM_RT: tuple[str, ...] = (
    "понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресень",
)
_WEEKDAY_PATS_RT: tuple[tuple[_re.Pattern[str], int], ...] = (
    (_re.compile(r"(?i)\bпонедельник\w*\b"), 0),
    (_re.compile(r"(?i)\bвторник\w*\b"), 1),
    (_re.compile(r"(?i)\bсред[ауыеой]\w*\b"), 2),
    (_re.compile(r"(?i)\bчетверг\w*\b"), 3),
    (_re.compile(r"(?i)\bпятниц[ауыеой]\w*\b"), 4),
    (_re.compile(r"(?i)\bсуббот[ауыеой]\w*\b"), 5),
    (_re.compile(r"(?i)\bвоскресень[еяюем]\w*\b"), 6),
)


def _extract_day_offset_rt(clause: str) -> tuple[int, str] | None:
    low = _replace_ru_num_spans(clause).lower().replace("ё", "е")
    if _re.search(r"\bпозавчера\b", low):
        return (-2, "позавчера")
    if _re.search(r"\bпослезавтра\b", low):
        return (2, "послезавтра")
    m_after = _re.search(r"\bчерез\s+(\d{1,3})\s+дн\w*\b", low)
    if m_after:
        n = int(m_after.group(1))
        return (n, f"через {n} дн.")
    m_ago = _re.search(r"\b(\d{1,3})\s+дн\w*\s+назад\b", low)
    if m_ago:
        n = int(m_ago.group(1))
        return (-n, f"{n} дн. назад")
    if _re.search(r"\bвчера\b", low):
        return (-1, "вчера")
    if _re.search(r"\bзавтра\b", low):
        return (1, "завтра")
    if _re.search(r"\bсегодня\b", low):
        return (0, "сегодня")
    return None


def _solve_weekday_shift_ru(user_text: str) -> dict[str, object] | None:
    raw = " ".join(str(user_text or "").strip().split())
    if not raw or len(raw) > 280:
        return None
    low = raw.lower().replace("ё", "е")
    if "какой" not in low or "день" not in low:
        return None
    q_idx = low.find("какой")
    cond_part = low[:q_idx]
    ask_part = low[q_idx:]
    if not cond_part.strip():
        if_idx = low.find("если")
        if if_idx <= 0:
            return None
        ask_part = low[:if_idx]
        cond_part = low[if_idx:]

    known_day: int | None = None
    for pat, d_idx in _WEEKDAY_PATS_RT:
        if pat.search(cond_part):
            known_day = d_idx
            break
    if known_day is None:
        return None
    cond_off = _extract_day_offset_rt(cond_part)
    ask_off = _extract_day_offset_rt(ask_part)
    if cond_off is None or ask_off is None:
        return None

    off1, lbl1 = cond_off
    off2, lbl2 = ask_off
    today_idx = (known_day - off1) % 7
    ans_idx = (today_idx + off2) % 7
    known_nom = _WEEKDAYS_NOM_RT[known_day]
    today_nom = _WEEKDAYS_NOM_RT[today_idx]
    ans_nom = _WEEKDAYS_NOM_RT[ans_idx]
    cond_verb = "будет" if off1 > 0 else (
        ("была" if known_day in (2, 4, 5) else ("было" if known_day == 6 else "был")) if off1 < 0 else ""
    )
    target_verb = "будет" if off2 > 0 else (
        ("была" if ans_idx in (2, 4, 5) else ("было" if ans_idx == 6 else "был")) if off2 < 0 else ""
    )
    cond_clause = f"Если сегодня {known_nom}" if off1 == 0 else f"Если {lbl1} {cond_verb} {known_nom}"
    if off2 == 0:
        summary = f"{cond_clause}, то сегодня {ans_nom}."
    elif off1 == 0:
        summary = f"Если сегодня {known_nom}, то {lbl2} {target_verb} {ans_nom}."
    else:
        summary = f"{cond_clause}, то сегодня {today_nom}, а {lbl2} {target_verb} {ans_nom}."
    return {
        "ok": True,
        "answer_idx": ans_idx,
        "answer_day": ans_nom,
        "answer_stem": _WEEKDAYS_STEM_RT[ans_idx],
        "today_day": today_nom,
        "target_offset": off2,
        "target_label": lbl2,
        "calc_tag": f"{CALC_OPEN_TOKEN}weekday(today={today_nom}, {off2:+d}) = {ans_nom}{CALC_CLOSE_TOKEN}",
        "russian_summary": summary,
    }


_OBLIQUE_NAME_TO_NOM_RT: dict[str, str] = {
    "павла": "Павел", "петра": "Пётр", "льва": "Лев", "ильи": "Илья", "никиты": "Никита",
    "луки": "Лука", "фомы": "Фома", "кузьмы": "Кузьма", "игоря": "Игорь",
    "алексея": "Алексей", "дмитрия": "Дмитрий", "сергея": "Сергей", "андрея": "Андрей",
    "николая": "Николай", "георгия": "Георгий", "василия": "Василий", "юрия": "Юрий",
    "евгения": "Евгений", "григория": "Григорий", "валерия": "Валерий", "анатолия": "Анатолий",
    "виталия": "Виталий", "арсения": "Арсений", "тимофея": "Тимофей", "матвея": "Матвей",
    "натальи": "Наталья", "марии": "Мария", "дарьи": "Дарья", "софии": "София", "софьи": "Софья",
    "юлии": "Юлия", "ксении": "Ксения", "евгении": "Евгения", "виктории": "Виктория",
    "анастасии": "Анастасия", "любови": "Любовь", "ольги": "Ольга", "елены": "Елена",
    "анны": "Анна", "маши": "Маша", "кати": "Катя", "тани": "Таня", "светы": "Света",
    "ирины": "Ирина", "марины": "Марина", "вероники": "Вероника", "алины": "Алина",
    "полины": "Полина", "татьяны": "Татьяна", "екатерины": "Екатерина", "светланы": "Светлана",
    "оксаны": "Оксана", "галины": "Галина", "нины": "Нина", "веры": "Вера", "нади": "Надя",
    "сони": "Соня", "ани": "Аня", "даши": "Даша", "юли": "Юля", "оли": "Оля",
    "лады": "Лада", "клары": "Клара", "алисы": "Алиса", "марты": "Марта", "эммы": "Эмма",
    "лауры": "Лаура", "милы": "Мила", "норы": "Нора", "розы": "Роза", "стеллы": "Стелла",
    "беллы": "Белла", "инги": "Инга", "киры": "Кира", "майи": "Майя", "риты": "Рита",
    "дины": "Дина", "зои": "Зоя", "яны": "Яна", "лизы": "Лиза", "паши": "Паша",
    "димы": "Дима", "коли": "Коля", "пети": "Петя", "вани": "Ваня", "миши": "Миша",
    "леши": "Лёша", "саши": "Саша", "васи": "Вася", "жени": "Женя",
}


def _fix_weekday_past_gender_ru(text: str) -> str:
    if not text or "был" not in text.lower():
        return text
    out = _re.sub(
        r"\b(Был|был)(?:о)?(\s+)(сред[аы]\b|пятниц[аы]\b|суббот[аы]\b)",
        lambda m: ("Была" if m.group(1)[0].isupper() else "была") + m.group(2) + m.group(3),
        text,
    )
    out = _re.sub(
        r"\b(Была|была|Было|было)(\s+)(понедельник\b|вторник\b|четверг\b)",
        lambda m: ("Был" if m.group(1)[0].isupper() else "был") + m.group(2) + m.group(3),
        out,
    )
    out = _re.sub(
        r"\b(Был|был|Была|была)(\s+)(воскресенье\b)",
        lambda m: ("Было" if m.group(1)[0].isupper() else "было") + m.group(2) + m.group(3),
        out,
    )
    out = _re.sub(
        r"\b(Сред[аы]|сред[аы]|Пятниц[аы]|пятниц[аы]|Суббот[аы]|суббот[аы])(\s+)был(?:о)?\b",
        r"\1\2была",
        out,
    )
    out = _re.sub(
        r"\b(Понедельник|понедельник|Вторник|вторник|Четверг|четверг)(\s+)(?:была|было)\b",
        r"\1\2был",
        out,
    )
    out = _re.sub(
        r"\b(Воскресенье|воскресенье)(\s+)был[а]?\b",
        r"\1\2было",
        out,
    )
    return out


_KNOWN_RU_WORDS_FILENAME = "known_ru_words.txt"
_KNOWN_RU_WORDS_MEM_CACHE: dict[str, tuple[int, frozenset[str]]] = {}
_CYR_WORD_SCAN_RE = _re.compile(r"[А-Яа-яЁё]+")
_VALID_RU_1LETTER_WORDS: frozenset[str] = frozenset({"а", "в", "и", "к", "о", "с", "у", "я"})
_VALID_RU_2LETTER_WORDS: frozenset[str] = frozenset(
    {
        "бы", "во", "вы", "да", "до", "ее", "ей", "же", "за", "из", "им", "их", "кг", "км", "ко",
        "ли", "мг", "ми", "мм", "мы", "на", "не", "ни", "но", "ну", "об", "он", "от", "пк", "по",
        "ре", "рб", "рф", "си", "см", "со", "те", "то", "ты", "уж", "ум", "ух", "фа", "эй", "юг", "яд", "ям", "яр",
    }
)
_VALID_RU_VOWELLESS_WORDS: frozenset[str] = frozenset(
    {"кг", "км", "мм", "см", "дм", "мг", "млн", "млрд", "пк", "рф", "рб", "гц"}
)
_IMPOSSIBLE_RU_HIATUS_SUBS: tuple[str, ...] = (
    "еов", "яов", "оов", "уов", "ыов", "иов", "ьов", "ъов", "аов", "эов", "юов",
)
_PROMPT_GROUNDING_STOPWORDS_RT: frozenset[str] = frozenset(
    {
        "а", "и", "в", "во", "на", "по", "за", "из", "из-за", "от", "до", "для", "про", "при", "под", "над", "об", "обо",
        "но", "да", "или", "либо", "что", "чтобы", "как", "так", "будто", "если", "когда", "пока", "хотя", "чем", "где",
        "куда", "откуда", "зачем", "почему", "сколько", "какой", "какая", "какое", "какие", "какого", "какому", "каком",
        "какую", "какой-то", "кто", "кого", "кому", "кем", "чей", "чья", "чье", "чьи", "это", "этот", "эта", "эти", "этого",
        "этой", "этом", "эту", "тот", "та", "те", "того", "той", "том", "ту", "он", "она", "оно", "они", "его", "ее", "их",
        "ему", "ей", "им", "ним", "ней", "них", "я", "меня", "мне", "мной", "мы", "нас", "нам", "нами", "ты", "тебя", "тебе",
        "вы", "вас", "вам", "вами", "мой", "моя", "мое", "мои", "моим", "моем", "твой", "твоя", "твои", "наш", "наша", "наши",
        "ваш", "ваша", "ваши", "свой", "своя", "свои", "себя", "себе", "сам", "сама", "сами", "самый", "самая", "самое", "самые",
        "весь", "вся", "все", "всех", "всем", "всего", "бы", "же", "ли", "не", "ни", "уже", "еще", "тоже", "также", "очень",
        "только", "прямо", "сейчас", "теперь", "потом", "затем", "тогда", "вчера", "сегодня", "завтра", "утром", "днем", "вечером",
        "ночью", "потому", "поэтому", "слишком", "через", "между", "после", "перед", "около", "вокруг", "внутри", "без", "против",
        "есть", "быть", "был", "была", "было", "были", "будет", "будут", "стал", "стала", "стало", "стали",
        "продолжи", "фразу", "закончи", "напиши", "опиши", "расскажи", "объясни", "скажи", "подскажи", "ответь", "перескажи",
        "сократи", "назови", "перечисли", "выведи", "составь", "приведи", "представь", "случится", "произойдет",
        "короткое", "коротким", "коротко", "предложение", "предложением", "предложения", "одним", "одной", "одного",
        "один", "одна", "одно", "два", "две", "двух", "три", "трех", "четыре", "четырех", "пять", "пяти", "пятую", "пятой",
        "пятая", "пятый", "пятого", "шесть", "семь", "восемь", "девять", "десять", "ровно", "любых", "любой", "любую",
        "слово", "слова", "слов", "используй", "используя", "простую", "простыми", "словами", "строго", "запятую", "точек",
        "номеров", "лишних", "нумерованный", "список", "такое", "зовут", "звать", "имени", "имя", "лица", "персонажа",
    }
)


def _expand_known_ru_wordforms_rt(raw_words: set[str]) -> frozenset[str]:
    extra_seed_vocab = {
        "мэри", "ананас", "манго", "киви", "виноград", "банан", "персик", "абрикос",
        "слива", "груша", "яблоко", "апельсин", "мандарин", "лимон", "гранат", "хурма", "дыня", "арбуз",
        "погулять", "поскакать", "поиграть", "лужайку", "лужайке", "полянку", "полянке", "зайка", "зайчик", "зайчика",
        "оруженосец", "милорд", "сударь", "доспехи", "доспехах", "латы", "латах", "копье", "копьем",
        "скакун", "скакуна", "крепость", "крепости", "салага", "салаги", "матрос", "матросы",
        "штурвал", "якорь", "палуба", "палубе", "паруса", "трюм", "трюме", "борт", "борту", "канат", "канаты",
        "качать", "качал", "качала", "качали", "зажглись", "зажглась", "зажегся",
        "зато", "независимо", "поровну", "логикой", "подсказками", "языком", "назад", "также", "против", "чуть",
        "вами", "ваша", "наша", "наши", "мое", "свои", "сами", "того", "той", "тот", "кому", "ней", "ним",
        "чей", "чья", "чье", "чьи", "обо", "готов", "рад", "должен", "должна", "уверен", "согласен", "способен",
        "обязан", "обязана", "провел", "провела", "нашла", "запомнил", "забыл", "забыла", "понял", "изучил",
        "уточнил", "уточнила", "помогла", "смог", "смогла", "мог", "могла", "освоил", "попробовал", "попробовала",
        "постаралась", "постарался", "ошиблась", "ошибся", "убедилась", "убедился", "убежден", "сосредоточен",
        "свободен", "внимателен", "привык", "знал", "знала", "думал", "думала", "хотел", "хотела", "интеллектуальный",
        "младше", "моложе", "короче", "дороже", "дешевле", "медленнее", "дорогой", "дешевый", "бронза", "сталь",
        "ртуть", "мышь", "пух", "варианты", "формы", "рождение", "усвоено", "грамм", "грамма", "тонна", "тонны",
        "центнер", "единица", "единицы", "процент", "миллион", "миллиард", "двести", "триста", "четыреста",
        "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот", "восемьдесят", "двум", "двумя", "трем", "тремя",
        "четырем", "четырьмя", "пятью", "шести", "шестью", "семи", "восьми", "восьмью", "девятью", "десятью",
        "одному", "одним", "заход", "захода", "заходов", "партия", "партии", "партий", "закладку", "вместимости",
        "варятся", "жарятся", "пекутся", "сохнут", "заряжаются", "стираются", "обрабатываются", "признаюсь",
        "многоходовые", "изнутри", "весов", "предпочитаю", "признать", "угадывания", "выдумывать", "наугад",
    }
    banned_stubs = {"осв", "вс", "рт", "ст", "обс", "бль"}
    expanded = {w for w in (raw_words | extra_seed_vocab) - banned_stubs if len(w) >= 3}
    for w in list(expanded):
        n = len(w)
        if n >= 5 and w.endswith(("ый", "ая", "ое", "ые", "ого", "ому", "ую")):
            st = w[:-3] if w.endswith(("ого", "ому")) else w[:-2]
            for suf in ("ый", "ая", "ое", "ые", "ого", "ому", "ым", "ом", "ую", "ой", "ых", "ыми"):
                expanded.add(st + suf)
        elif n >= 5 and w.endswith(("ий", "яя", "ее", "ие", "его", "ему", "юю")):
            st = w[:-3] if w.endswith(("его", "ему")) else w[:-2]
            for suf in ("ий", "яя", "ее", "ие", "его", "ему", "им", "ем", "юю", "ей", "их", "ими"):
                expanded.add(st + suf)
        elif n >= 5 and w[-1] in "бвгджзклмнпрстфхцчшщ":
            for suf in ("а", "у", "ом", "е", "ы", "и", "ов", "ам", "ами", "ах"):
                expanded.add(w + suf)
        elif n >= 5 and w.endswith("а") and w[-2] in "бвгджзклмнпрстфхцчшщ":
            st = w[:-1]
            for suf in ("а", "ы", "и", "е", "у", "ой", "ам", "ами", "ах"):
                expanded.add(st + suf)
        elif n >= 5 and w.endswith("о") and w[-2] in "бвгдзклмнпрстфх":
            st = w[:-1]
            for suf in ("о", "а", "у", "ом", "е", "ам", "ами", "ах"):
                expanded.add(st + suf)
        elif n >= 6 and w.endswith(("ать", "ает", "ают", "ала", "али")) and w[-4] in "бвгджзклмнпрстфхцчшщ":
            st = w[:-3]
            for suf in ("ать", "аю", "аешь", "ает", "аем", "ают", "ал", "ала", "ало", "али", "ался", "алась", "алось", "ались", "ается", "аются"):
                expanded.add(st + suf)
        elif n >= 6 and w.endswith(("ить", "ила", "или")) and w[-4] in "бвгджзклмнпрстфхцчшщ":
            st = w[:-3]
            for suf in ("ить", "ит", "ат", "ят", "ил", "ила", "ило", "или", "ился", "илась", "илось", "ились"):
                expanded.add(st + suf)
    return frozenset(expanded | _VALID_RU_1LETTER_WORDS | _VALID_RU_2LETTER_WORDS)


def _load_known_ru_words_rt(seed_dir: Path) -> frozenset[str]:
    """Load valid lowercase Cyrillic wordforms (`ё -> е`) in `< 20 ms` (`~3 ms` from `known_ru_words.txt`)."""
    lex_candidates = [
        seed_dir / _KNOWN_RU_WORDS_FILENAME,
        seed_dir.parent / "skynet-seed-v0.1" / _KNOWN_RU_WORDS_FILENAME,
    ]
    base_fs: frozenset[str] | None = None
    for lp in lex_candidates:
        if lp.is_file():
            try:
                st = lp.stat()
                if st.st_size > 64:
                    ckey = str(lp)
                    hit = _KNOWN_RU_WORDS_MEM_CACHE.get(ckey)
                    if hit is not None and hit[0] == st.st_mtime_ns:
                        base_fs = hit[1]
                    else:
                        base_fs = frozenset(w for w in lp.read_text(encoding="utf-8").splitlines() if w)
                        _KNOWN_RU_WORDS_MEM_CACHE[ckey] = (st.st_mtime_ns, base_fs)
                    break
            except OSError:
                continue

    if base_fs is None:
        curr_candidates = [
            seed_dir / "curriculum_cache.jsonl",
            seed_dir.parent / "skynet-seed-v0.1" / "curriculum_cache.jsonl",
        ]
        for cp in curr_candidates:
            if cp.is_file():
                try:
                    st_c = cp.stat()
                    if st_c.st_size > 64:
                        ckey_c = str(cp)
                        hit_c = _KNOWN_RU_WORDS_MEM_CACHE.get(ckey_c)
                        if hit_c is not None and hit_c[0] == st_c.st_mtime_ns:
                            base_fs = hit_c[1]
                        else:
                            uniq_raw = set(_CYR_WORD_SCAN_RE.findall(cp.read_text(encoding="utf-8")))
                            base_fs = _expand_known_ru_wordforms_rt({w.lower().replace("ё", "е") for w in uniq_raw})
                            _KNOWN_RU_WORDS_MEM_CACHE[ckey_c] = (st_c.st_mtime_ns, base_fs)
                            try:
                                out_lp = seed_dir / _KNOWN_RU_WORDS_FILENAME
                                tmp_lp = out_lp.with_name(f".{out_lp.name}.{os.getpid()}.tmp")
                                tmp_lp.write_bytes(("\n".join(sorted(base_fs)) + "\n").encode("utf-8"))
                                os.replace(tmp_lp, out_lp)
                            except OSError:
                                pass
                        break
                except OSError:
                    continue

    if base_fs is None:
        return frozenset()

    teacher_p = seed_dir / "teacher_lessons.jsonl"
    if teacher_p.is_file():
        try:
            if teacher_p.stat().st_size > 8:
                t_raw = {w.lower().replace("ё", "е") for w in _CYR_WORD_SCAN_RE.findall(teacher_p.read_text(encoding="utf-8"))}
                if t_raw - base_fs:
                    return base_fs | _expand_known_ru_wordforms_rt(t_raw)
        except OSError:
            pass
    return base_fs


def _extract_prompt_known_words_rt(clean_prompt: str) -> frozenset[str]:
    if not clean_prompt:
        return frozenset()
    raw = {w.lower().replace("ё", "е") for w in _CYR_WORD_SCAN_RE.findall(clean_prompt)}
    out = set(raw)
    for w in raw:
        if len(w) >= 4:
            if w[-1] in "аеиоуыэюяйь":
                st = w[:-2] if (len(w) >= 6 and w.endswith(("ой", "ей", "ую", "юю", "ом", "ем", "ых", "их"))) else w[:-1]
                if len(st) >= 3:
                    out.add(st)
                    for suf in ("а", "я", "е", "и", "ы", "у", "ю", "ой", "ей", "ом", "ем", "ую", "юю"):
                        out.add(st + suf)
            else:
                for suf in ("а", "е", "у", "ом", "ы", "и", "ов"):
                    out.add(w + suf)
    return frozenset(out)


def _is_valid_ru_wordform_rt(
    w_orig: str,
    *,
    next_char: str,
    prev_is_digit: bool,
    known_words: frozenset[str],
    prompt_words: frozenset[str],
) -> bool:
    w_low = w_orig.lower().replace("ё", "е")
    n = len(w_low)
    if n == 0:
        return True
    if w_low in prompt_words:
        return True
    if w_low[0] in "ьъы":
        return False
    if any(h in w_low for h in _IMPOSSIBLE_RU_HIATUS_SUBS):
        return False
    if n >= 3 and any(w_low[i] == w_low[i + 1] == w_low[i + 2] for i in range(n - 2)):
        return False
    if n == 1:
        if w_low in _VALID_RU_1LETTER_WORDS:
            return True
        if w_orig.isupper() and next_char == ".":
            return True
        if prev_is_digit and w_low in ("м", "ч", "г", "л", "с"):
            return True
        return False
    if not any(ch in "аеиоуыэюя" for ch in w_low):
        return w_low in _VALID_RU_VOWELLESS_WORDS
    if n == 2:
        return w_low in _VALID_RU_2LETTER_WORDS
    if not known_words:
        return True
    return w_low in known_words


def _find_first_oov_mutant_span_rt(
    text: str,
    *,
    check_trailing_word: bool,
    known_words: frozenset[str],
    prompt_words: frozenset[str],
) -> tuple[int, str] | None:
    if not text or not known_words:
        return None
    # Blank out fenced ```...``` and inline `...` code spans preserving exact char indices
    masked = _re.sub(
        r"```[\s\S]*?```|`[^`\n]*`",
        lambda m: " " * (m.end() - m.start()),
        text,
    )
    matches = list(_CYR_WORD_SCAN_RE.finditer(masked))
    if not matches:
        return None
    text_len = len(masked)
    for idx_m, m in enumerate(matches):
        end_i = m.end()
        if (not check_trailing_word) and idx_m == len(matches) - 1 and end_i == text_len:
            # Final word at the very end of current draft may still receive continuation subtokens
            continue
        w_orig = m.group(0)
        next_ch = masked[end_i] if end_i < text_len else ""
        prev_slice = masked[max(0, m.start() - 3) : m.start()].strip()
        prev_is_digit = bool(prev_slice and prev_slice[-1].isdigit())
        if not _is_valid_ru_wordform_rt(
            w_orig,
            next_char=next_ch,
            prev_is_digit=prev_is_digit,
            known_words=known_words,
            prompt_words=prompt_words,
        ):
            return (m.start(), w_orig)
    return None


def _extract_prompt_grounding_rt(clean_prompt: str) -> dict[str, object] | None:
    """Extract substantive nouns / proper names (`>= 4` Cyrillic letters) actually present in `<|user|>` for soft `<= +1.4` logit boost (`0` regex answer templates!)."""
    s = " ".join(str(clean_prompt or "").split())
    if not s:
        return None
    neg_stems_local = _extract_negative_stems_runtime(s)
    seen_low: set[str] = set()
    boost_words: list[str] = []
    for idx_w, m_w in enumerate(_CYR_WORD_SCAN_RE.finditer(s)):
        w_raw = m_w.group(0)
        if len(w_raw) < 4:
            continue
        w_low = w_raw.lower().replace("ё", "е")
        if w_low in _PROMPT_GROUNDING_STOPWORDS_RT:
            continue
        if neg_stems_local and any(st in w_low for st in neg_stems_local):
            continue
        # Prioritize proper names (capitalized mid-sentence) and substantive content nouns
        if w_low not in seen_low:
            seen_low.add(w_low)
            boost_words.append(w_raw)
            if idx_w > 0 and w_raw[0].isupper():
                pass
            elif w_raw[0].isupper():
                boost_words.append(w_raw.lower())
        if len(boost_words) >= 18:
            break
    if not boost_words:
        return None
    boost_strings = tuple(dict.fromkeys([*(f" {w}" for w in boost_words), *boost_words]))
    return {
        "kind": "lexical_entity_boost",
        "boost_strings": boost_strings,
        "boost_weight": 1.25,
    }


def _extract_valid_completed_sentences_rt(
    draft_text: str,
    known_words: frozenset[str] | None = None,
    prompt_words: frozenset[str] | None = None,
) -> str:
    s = str(draft_text or "").strip()
    if not s:
        return ""
    if known_words:
        mut = _find_first_oov_mutant_span_rt(
            s,
            check_trailing_word=True,
            known_words=known_words,
            prompt_words=prompt_words or frozenset(),
        )
        if mut is not None:
            s = s[: mut[0]].strip()
            if not s:
                return ""
    last_end = -1
    for m in _re.finditer(r"[.!?]+(?=\s|$|[»\"'])", s):
        end_pos = m.end()
        while end_pos < len(s) and s[end_pos] in "»\"')":
            end_pos += 1
        last_end = end_pos
    if last_end <= 0:
        return ""
    prefix = s[:last_end].strip()
    words = _re.findall(r"[А-Яа-яЁёA-Za-z0-9]+", prefix)
    if len(words) < 6:
        return ""
    if prefix.count("(") != prefix.count(")") or prefix.count("«") != prefix.count("»"):
        return ""
    if _re.search(r"(?:[0-9][А-Яа-яЁё]|[А-Яа-яЁё][0-9]|[A-Za-z][А-Яа-яЁё]|[А-Яа-яЁё][A-Za-z])", prefix):
        return ""
    last_w = words[-1].lower().replace("ё", "е")
    if last_w in ("и", "а", "но", "или", "что", "как", "в", "во", "на", "по", "за", "из", "от", "до", "для", "ни", "не", "к", "у", "о"):
        return ""
    return prefix
_MALE_A_NAMES_RT: frozenset[str] = frozenset(
    {"Илья", "Никита", "Лука", "Фома", "Кузьма", "Саша", "Петя", "Ваня", "Коля", "Миша", "Дима", "Паша", "Лёша"}
)
_OBLIQUE_COMMON_NOUN_TO_NOM_RT: dict[str, str] = {
    "ели": "ель", "меди": "медь", "стали": "сталь", "ртути": "ртуть", "бронзы": "бронза",
    "мыши": "мышь", "рыси": "рысь", "лошади": "лошадь", "ночи": "ночь", "осени": "осень",
    "весны": "весна", "зимы": "зима", "лета": "лето", "золота": "золото", "серебра": "серебро",
    "железа": "железо", "олова": "олово", "стекла": "стекло", "дерева": "дерево", "озера": "озеро",
    "моря": "море", "солнца": "солнце", "ручья": "ручей", "воробья": "воробей", "муравья": "муравей",
    "камня": "камень", "огня": "огонь", "угля": "уголь", "тополя": "тополь", "корабля": "корабль",
    "автомобиля": "автомобиль", "медведя": "медведь", "оленя": "олень", "клёна": "клён", "клена": "клён",
    "орла": "орёл", "зайца": "заяц", "льва": "лев", "берёзы": "берёза", "березы": "берёза",
}
_COMP_STOPWORDS_RT: frozenset[str] = frozenset(
    {
        "а", "и", "но", "да", "или", "что", "кто", "чем", "же", "то", "он", "она", "оно", "они",
        "этот", "эта", "это", "всех", "них", "еще", "ещё", "гораздо", "заметно", "немного", "чуть", "сильно",
    }
)
_COMP_AXES_RT: dict[str, tuple[str, int, str, str, str, str]] = {
    "выше": ("height", 1, "высокий", "высокая", "низкий", "низкая"),
    "ниже": ("height", -1, "высокий", "высокая", "низкий", "низкая"),
    "старше": ("age", 1, "старший", "старшая", "младший", "младшая"),
    "младше": ("age", -1, "старший", "старшая", "младший", "младшая"),
    "моложе": ("age", -1, "старший", "старшая", "младший", "младшая"),
    "быстрее": ("speed", 1, "быстрый", "быстрая", "медленный", "медленная"),
    "медленнее": ("speed", -1, "быстрый", "быстрая", "медленный", "медленная"),
    "тяжелее": ("weight", 1, "тяжёлый", "тяжёлая", "лёгкий", "лёгкая"),
    "легче": ("weight", -1, "тяжёлый", "тяжёлая", "лёгкий", "лёгкая"),
    "длиннее": ("length", 1, "длинный", "длинная", "короткий", "короткая"),
    "короче": ("length", -1, "длинный", "длинная", "короткий", "короткая"),
    "дороже": ("price", 1, "дорогой", "дорогая", "дешёвый", "дешёвая"),
    "дешевле": ("price", -1, "дорогой", "дорогая", "дешёвый", "дешёвая"),
    "сильнее": ("strength", 1, "сильный", "сильная", "слабый", "слабая"),
    "слабее": ("strength", -1, "сильный", "сильная", "слабый", "слабая"),
}
_COMP_NEUTER_PAIR_RT: dict[str, tuple[str, str]] = {
    "height": ("высокое", "низкое"),
    "age": ("старшее", "младшее"),
    "speed": ("быстрое", "медленное"),
    "weight": ("тяжёлое", "лёгкое"),
    "length": ("длинное", "короткое"),
    "price": ("дорогое", "дешёвое"),
    "strength": ("сильное", "слабое"),
}
_COMP_EDGE_RT_RE = _re.compile(
    r"\b([А-Яа-яЁё]{2,22})\s+(?:(?:гораздо|заметно|немного|чуть|сильно)\s+)?"
    r"(выше|ниже|старше|младше|моложе|быстрее|медленнее|тяжелее|легче|длиннее|короче|дороже|дешевле|сильнее|слабее)"
    r"((?:,?\s+чем)?)\s+([А-Яа-яЁё]{2,22})\b"
)


def _lemmatize_entity_rt(
    token: str,
    known_nominatives: set[str],
    *,
    is_proper: bool,
    has_chem: bool = False,
) -> str:
    low_orig = token.lower()
    low = low_orig.replace("ё", "е")
    if is_proper and low in _OBLIQUE_NAME_TO_NOM_RT:
        cand = _OBLIQUE_NAME_TO_NOM_RT[low]
        for kn in known_nominatives:
            if kn.lower().replace("ё", "е") == cand.lower().replace("ё", "е"):
                return kn
        return cand
    if (not is_proper) and not has_chem:
        if low_orig in _OBLIQUE_COMMON_NOUN_TO_NOM_RT:
            return _OBLIQUE_COMMON_NOUN_TO_NOM_RT[low_orig]
        if low in _OBLIQUE_COMMON_NOUN_TO_NOM_RT:
            return _OBLIQUE_COMMON_NOUN_TO_NOM_RT[low]
    for kn in known_nominatives:
        kn_low = kn.lower().replace("ё", "е")
        if low == kn_low:
            return kn
        if len(kn_low) >= 3 and (
            low == kn_low + "а"
            or low == kn_low + "я"
            or (kn_low.endswith(("а", "я")) and low[:-1] == kn_low[:-1] and low[-1] in ("ы", "и", "у", "ю", "е"))
            or (kn_low.endswith("й") and low == kn_low[:-1] + "я")
            or (kn_low.endswith("ь") and low == kn_low[:-1] + "я")
        ):
            return kn
    if has_chem:
        return token if is_proper else low_orig
    if not is_proper:
        if low_orig.endswith("ии") and len(low_orig) >= 4:
            return low_orig[:-2] + "ия"
        if low_orig.endswith("ы") and len(low_orig) >= 4:
            return low_orig[:-1] + "а"
        if low_orig.endswith("и") and len(low_orig) >= 4 and low[-2] in "гкхжшчщ":
            return low_orig[:-1] + "а"
        if low_orig.endswith("а") and len(low_orig) >= 4 and low[-2] not in "аеёиоуыэюя":
            return low_orig[:-1]
        return low_orig
    if low.endswith("а") and len(token) >= 4 and low[-2] not in "аеёиоуыэюя":
        return token[:-1]
    return token


def _is_fem_entity_rt(nom_name: str) -> bool:
    if nom_name in _MALE_A_NAMES_RT:
        return False
    return nom_name.lower().endswith(("а", "я", "вь", "ель", "медь", "сталь", "ртуть", "мышь", "рысь", "лошадь", "осень", "ночь"))


def _solve_transitive_chain_ru(user_text: str) -> dict[str, object] | None:
    raw = " ".join(str(user_text or "").strip().split())
    if not raw or len(raw) > 340:
        return None
    low_raw = raw.lower().replace("ё", "е")
    if not any(qw in low_raw for qw in ("кто", "какой", "какая", "какое", "что")):
        return None
    raw_matches = [
        m
        for m in _COMP_EDGE_RT_RE.finditer(raw)
        if m.group(1).lower().replace("ё", "е") not in _COMP_STOPWORDS_RT
        and m.group(4).lower().replace("ё", "е") not in _COMP_STOPWORDS_RT
    ]
    if len(raw_matches) < 2:
        return None
    has_mid_upper = any(
        (m.start(1) > 0 and raw[m.start(1) - 1] not in ".!?" and (m.start(1) < 2 or raw[m.start(1) - 2] not in ".!?") and m.group(1)[0].isupper())
        or m.group(4)[0].isupper()
        for m in raw_matches
    )
    is_proper = ("кто" in low_raw) or has_mid_upper
    nominatives = {
        (m.group(1) if is_proper else m.group(1).lower())
        for m in raw_matches
    }
    axis_meta = _COMP_AXES_RT[raw_matches[0].group(2).lower()]
    axis_id = axis_meta[0]

    edges: list[tuple[str, str]] = []
    nodes: set[str] = set()
    for m in raw_matches:
        lhs_raw, comp_w, chem_part, rhs_raw = m.group(1), m.group(2).lower(), m.group(3), m.group(4)
        c_meta = _COMP_AXES_RT.get(comp_w)
        if c_meta is None or c_meta[0] != axis_id:
            return None
        lhs_in = lhs_raw if is_proper else lhs_raw.lower()
        rhs_in = rhs_raw if is_proper else rhs_raw.lower()
        lhs = _lemmatize_entity_rt(lhs_in, nominatives, is_proper=is_proper, has_chem=True)
        rhs = _lemmatize_entity_rt(rhs_in, nominatives, is_proper=is_proper, has_chem=bool(chem_part.strip()))
        if lhs == rhs:
            return None
        edges.append((lhs, rhs) if c_meta[1] > 0 else (rhs, lhs))
        nodes.add(lhs)
        nodes.add(rhs)

    if len(nodes) < 3 or len(nodes) > 6:
        return None
    adj: dict[str, set[str]] = {nd: set() for nd in nodes}
    indeg: dict[str, int] = {nd: 0 for nd in nodes}
    for hi, lo in edges:
        if lo not in adj[hi]:
            adj[hi].add(lo)
            indeg[lo] += 1
    order: list[str] = []
    ready = [nd for nd, d in indeg.items() if d == 0]
    while ready:
        if len(ready) != 1:
            return None
        cur = ready.pop()
        order.append(cur)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
    if len(order) != len(nodes):
        return None

    e_max, e_min = order[0], order[-1]
    _, _, max_m, max_f, min_m, min_f = axis_meta
    max_n, min_n = _COMP_NEUTER_PAIR_RT[axis_id]
    q_tail = raw[raw_matches[-1].end() :].lower().replace("ё", "е")
    pos_max = -1
    for kw in (max_m[:4], "выше всех", "старше всех", "быстрее всех", "тяжелее всех", "сильнее всех"):
        idx = q_tail.find(kw)
        if idx >= 0 and (pos_max < 0 or idx < pos_max):
            pos_max = idx
    pos_min = -1
    for kw in (min_m[:4], "ниже всех", "младше всех", "моложе всех", "медленнее всех", "легче всех", "слабее всех"):
        idx = q_tail.find(kw)
        if idx >= 0 and (pos_min < 0 or idx < pos_min):
            pos_min = idx

    use_neuter_q = ("какое" in q_tail) or ("самое" in q_tail)
    if use_neuter_q:
        max_phrase = f"самое {max_n}"
        min_phrase = f"самое {min_n}"
    else:
        max_phrase = f"самая {max_f}" if _is_fem_entity_rt(e_max) else (f"самое {max_n}" if e_max.endswith(("о", "е")) else f"самый {max_m}")
        min_phrase = f"самая {min_f}" if _is_fem_entity_rt(e_min) else (f"самое {min_n}" if e_min.endswith(("о", "е")) else f"самый {min_m}")
    chain_str = " > ".join(order)
    ask_both = (pos_min >= 0 and pos_max >= 0) or (pos_min < 0 and pos_max < 0)
    if pos_min >= 0 and pos_max >= 0:
        summary = (
            f"{min_phrase.capitalize()} — {e_min}, а {max_phrase} — {e_max} ({chain_str})."
            if pos_min < pos_max
            else f"{max_phrase.capitalize()} — {e_max}, а {min_phrase} — {e_min} ({chain_str})."
        )
    elif pos_min >= 0:
        summary = f"{min_phrase.capitalize()} из них — {e_min} ({chain_str})."
    else:
        summary = f"{max_phrase.capitalize()} из них — {e_max} ({chain_str})."
    return {
        "ok": True,
        "order": order,
        "max_entity": e_max,
        "min_entity": e_min,
        "ask_min": pos_min >= 0 or ask_both,
        "ask_max": pos_max >= 0 or ask_both,
        "calc_tag": f"{CALC_OPEN_TOKEN}order({chain_str}): max={e_max}, min={e_min}{CALC_CLOSE_TOKEN}",
        "russian_summary": summary,
    }


# ---------------------------------------------------------------------------
# Multi-Word Negative Constraint Stemmer & Format / Word-Limit Post-Verification
# ---------------------------------------------------------------------------

_NEG_CLAUSE_RT_RE = _re.compile(
    r"(?i)(?:не\s+(?:использу(?:й|йте|я)|употребля(?:й|йте|я))\s+(?:слов[ао]?|корн[ией])|"
    r"без\s+(?:использования\s+|употребления\s+)?слов[ао]?)\s*:?\s*([^\n.?!]+)"
)
_NEG_QUOTED_RT_RE = _re.compile(r"[\"«'`]([А-Яа-яЁёA-Za-z-]{2,32})[\"»'`]")
_NEG_STOPWORDS_RT: frozenset[str] = frozenset(
    {
        "и", "или", "а", "но", "также", "ни", "слово", "слова", "слов", "корень", "корни",
        "однокоренные", "однокоренных", "однокоренными", "им", "ним", "них", "производные",
        "формы", "форм", "варианты", "их",
    }
)
_EXPLICIT_STEM_ALTS_RT: dict[str, tuple[str, ...]] = {
    "снег": ("снег", "снеж"),
    "снеж": ("снег", "снеж"),
    "холод": ("холод", "охлажд"),
    "мороз": ("мороз", "морож"),
    "дерево": ("дерев", "древес", "дров"),
    "дерев": ("дерев", "древес", "дров"),
    "лес": ("лес",),
    "вода": ("вод",),
    "огонь": ("огон", "огн"),
    "ветер": ("ветер", "ветр"),
    "лёд": ("лед", "льд", "ледян"),
    "лед": ("лед", "льд", "ледян"),
    "солнце": ("солнц", "солнеч"),
    "дождь": ("дожд",),
    "туча": ("туч",),
    "жара": ("жар",),
    "зной": ("зной", "знои"),
    "песок": ("песок", "песк", "песчан"),
    "волна": ("волн",),
    "луна": ("лун",),
    "звезда": ("звезд",),
    "трава": ("трав",),
    "камень": ("камен", "камн"),
    "река": ("рек", "реч"),
    "облако": ("облак", "облач"),
    "свет": ("свет", "свеч", "освещ"),
    "пух": ("пух", "пуш"),
}
_RU_INFL_ENDINGS_RT: tuple[str, ...] = (
    "ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими",
    "ая", "яя", "ое", "ее", "ые", "ие", "ой", "ей", "ый", "ий",
    "ам", "ям", "ах", "ях", "ом", "ем", "ов", "ев", "ью", "ия",
    "а", "я", "о", "е", "ы", "и", "у", "ю", "ь",
)


def _extract_negative_stems_runtime(user_text: str) -> tuple[str, ...]:
    raw = str(user_text or "").strip()
    if not raw:
        return ()
    m = _NEG_CLAUSE_RT_RE.search(raw)
    if not m:
        return ()
    tail_clean = _re.sub(r"\([^)]*однокорен[^)]*\)", " ", m.group(1), flags=_re.IGNORECASE)
    quoted = [w.strip().lower().replace("ё", "е") for w in _NEG_QUOTED_RT_RE.findall(tail_clean)]
    words: list[str] = []
    seen_w: set[str] = set()
    for qw in quoted:
        if len(qw) >= 2 and qw not in _NEG_STOPWORDS_RT and qw not in seen_w:
            seen_w.add(qw)
            words.append(qw)
    if not words:
        for tok in _re.findall(r"[А-Яа-яЁёA-Za-z-]{2,32}", tail_clean):
            w = tok.lower().replace("ё", "е")
            if w in _NEG_STOPWORDS_RT or w.startswith("однокорен"):
                continue
            if w not in seen_w:
                seen_w.add(w)
                words.append(w)
    words = words[:8]
    if not words:
        return ()

    stems: list[str] = []
    seen_s: set[str] = set()

    def _add_st(s: str) -> None:
        sc = s.strip().lower().replace("ё", "е")
        if len(sc) >= 3 and sc not in seen_s:
            seen_s.add(sc)
            stems.append(sc)

    for w in words:
        if len(w) == 2 and w not in seen_s:
            seen_s.add(w)
            stems.append(w)
            continue
        _add_st(w)
        if w in _EXPLICIT_STEM_ALTS_RT:
            for alt in _EXPLICIT_STEM_ALTS_RT[w]:
                _add_st(alt)
        base = w
        for suf in _RU_INFL_ENDINGS_RT:
            if w.endswith(suf) and (len(w) - len(suf)) >= 3:
                base = w[: -len(suf)]
                break
        _add_st(base)
        if base in _EXPLICIT_STEM_ALTS_RT:
            for alt in _EXPLICIT_STEM_ALTS_RT[base]:
                _add_st(alt)
        if len(base) >= 4:
            last = base[-1]
            if last in ("г", "з"):
                _add_st(base[:-1] + "ж")
            elif last == "к":
                _add_st(base[:-1] + "ч")
            elif last == "х":
                _add_st(base[:-1] + "ш")
    return tuple(stems)


_COMPRESS_LIMIT_RE = _re.compile(
    r"(?i)\bсократи\w*\b[^:\"\n]{0,70}?\bдо\s+(\d{1,2}|двух|трех|трёх|четырех|четырёх|пяти|шести|семи|восьми)\s+слов\b"
)
_TRAILING_DANGLING_WORDS: frozenset[str] = frozenset(
    {"и", "а", "но", "да", "или", "в", "на", "с", "со", "к", "ко", "по", "из", "из-за", "от", "до", "для", "у", "о", "об", "за", "над", "под"}
)


def _postcheck_strict_format_ru(clean_prompt: str, final_text: str) -> str:
    if not final_text:
        return final_text
    low_p = clean_prompt.lower().replace("ё", "е")

    # 1. Strict comma-separated items WITHOUT periods, numbers, or intro words
    if "через запятую" in low_p and any(
        k in low_p for k in ("без точек", "без точки", "без номеров", "без нумерации", "без лишних слов", "без вступлений")
    ):
        norm_p = _replace_ru_num_spans(low_p)
        m_cnt = _re.search(r"\b(?:ровно\s+|любых\s+)?(\d{1,2})\b", norm_p)
        req_k = int(m_cnt.group(1)) if m_cnt else 0
        cand = final_text.strip()
        if ":" in cand and len(cand.split(":", 1)[0].split()) <= 6:
            cand = cand.split(":", 1)[1].strip()
        raw_items = _re.split(r"[,\n;]+", cand)
        cleaned_items: list[str] = []
        for it in raw_items:
            s = _re.sub(r"^\s*(?:\d+[.)]\s*|[-•–—]\s*)", "", it).strip()
            s = s.strip(" .!?:;\"'«»")
            s = _re.sub(r"\s+", " ", s)
            if s and not _re.fullmatch(r"\d+", s):
                cleaned_items.append(s)
        if len(cleaned_items) >= 2:
            if 2 <= req_k <= len(cleaned_items):
                cleaned_items = cleaned_items[:req_k]
            return ", ".join(cleaned_items)

    # 2. Hard word-limit sentence compression (`Сократи ... до N слов`)
    m_comp = _COMPRESS_LIMIT_RE.search(low_p)
    if m_comp:
        raw_lim = m_comp.group(1)
        if raw_lim.isdigit():
            max_w = int(raw_lim)
        else:
            parsed = _parse_ru_words([raw_lim])
            max_w = int(parsed) if parsed is not None else 5
        if 2 <= max_w <= 12:
            cand = final_text.strip().strip("\"«»'")
            if ":" in cand and len(cand.split(":", 1)[0].split()) <= 4:
                cand = cand.split(":", 1)[1].strip().strip("\"«»'")
            first_sent = _re.split(r"(?<=[.!?])\s+", cand)[0].strip()
            word_spans = list(_re.finditer(r"[А-Яа-яЁёA-Za-z0-9]+(?:-[А-Яа-яЁёA-Za-z0-9]+)*", first_sent))
            if len(word_spans) > max_w:
                kept = [ws.group(0) for ws in word_spans[:max_w]]
                while len(kept) > 2 and kept[-1].lower().replace("ё", "е") in _TRAILING_DANGLING_WORDS:
                    kept.pop()
                return " ".join(kept).rstrip(".,;:!?") + "."
            if first_sent and len(word_spans) >= 2 and cand != first_sent:
                return first_sent

    return final_text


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


def _fix_orphan_parens_segment(seg: str) -> str:
    if "(" not in seg and ")" not in seg:
        return seg
    chars: list[str] = []
    open_positions: list[int] = []
    for ch in seg:
        if ch == "(":
            open_positions.append(len(chars))
            chars.append(ch)
        elif ch == ")":
            if open_positions:
                open_positions.pop()
                chars.append(ch)
            # else: drop orphan closing `)`
        else:
            chars.append(ch)
    if open_positions:
        for pos in reversed(open_positions):
            chars[pos] = ""
    out = "".join(chars)
    out = _re.sub(r"[ \t]{2,}", " ", out)
    out = _re.sub(r"\s+([.,!?;:])", r"\1", out)
    return out.strip()


def _fix_orphan_parens(text: str) -> str:
    if not text or ("(" not in text and ")" not in text):
        return text
    parts = _DAEMON_CODE_SPAN_SPLIT_RE.split(text)
    if len(parts) == 1:
        return _fix_orphan_parens_segment(text)
    rebuilt = [
        p if (p.startswith("`")) else _fix_orphan_parens_segment(p)
        for p in parts
    ]
    return "".join(rebuilt).strip()


def _honest_shield_reply_text(prompt_q: str, *, is_male: bool = False) -> str:
    low_q = " ".join(str(prompt_q or "").lower().replace("ё", "е").split())
    # 1. Multi-step combinatorial puzzles (river crossings, pouring, weighings)
    if _re.search(
        r"\b(?:как\s+(?:перевезти|переправить|перелить|разделить|взвесить|отмерить)|"
        r"перелив\w*|взвешиван\w*|переправ\w*|за\s+сколько\s+(?:ходов|шагов|взвешиваний)|"
        r"волк\w*.*коз\w*.*капуст\w*|в\s+лодку\s+помеща\w*)\b",
        low_q,
    ):
        return (
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать "
            "и не хочу выдумывать неверные шаги наугад."
        )
    # 2. Exact physical/reference constants & obscure dates
    if _re.search(
        r"\b(?:сколько\s+весит\s+(?:один\s+)?литр|какова\s+(?:точная\s+)?плотност\w*|"
        r"точная\s+температура\s+плавлен\w*|температура\s+плавлен\w*|удельная\s+теплоемкост\w*|"
        r"вязкост\w*|коэффициент\s+теплового\s+расширен\w*|сколько\s+(?:точно\s+)?молекул|"
        r"до\s+(?:микрограмма|миллиграмма)|в\s+каком\s+году\b)\b",
        low_q,
    ):
        return (
            "Честно скажу: я не знаю точного значения этой величины в локальной памяти "
            "и предпочитаю прямо признать это вместо угадывания."
        )
    # 3. Live real-time clocks, weather outside, exchange rates & breaking news
    if _re.search(
        r"\b(?:погод\w*|за\s+окном|какое\s+сегодня\s+число|сегодняшн\w*\s+числ\w*|"
        r"сколько\s+сейчас\s+времен\w*|который\s+час|курс\w*\s+(?:валют|доллар|евро|рубл|биткоин)|"
        r"свеж\w*\s+новост\w*|главные\s+мировые\s+новост\w*|пробк\w*\s+сейчас|"
        r"расписани\w*\s+(?:самолет|поезд)|выиграл\s+(?:последний\s+)?чемпионат)\b",
        low_q,
    ):
        return (
            "Изнутри локальных весов у меня нет прямого доступа к часам, погоде за окном или интернету — "
            "включите «Свежий поиск» или спросите голосового помощника Скайнет."
        )
    # 4. General narrow unstudied topic
    return (
        "Пока я ещё не изучал эту узкую тему в своей локальной памяти и не хочу угадывать наугад — "
        "зато охотно помогу с русским языком, логикой, счётом или кодом Python."
        if is_male
        else "Пока я ещё не изучала эту узкую тему в своей локальной памяти и не хочу угадывать наугад — "
        "зато охотно помогу с русским языком, логикой, счётом или кодом Python."
    )


_CONTINUATION_WRAPPER_RT_RE = _re.compile(
    r"(?i)^(?:продолжи\s+(?:фразу|предложение|реплику|ритмическую\s+фразу|диалог)|"
    r"закончи\s+(?:фразу|предложение)|допиши\s+(?:фразу|предложение))"
    r"(?:\s+(?:по\s+смыслу|грамматически\s+правильно|естественно|в\s+диалоге|без\s+сч[её]та\s+цифр\s+дальше))?\s*[:—–-]\s*"
)


def _extract_continuation_anchor_rt(clean_prompt: str) -> str:
    """Extract the user's own unfinished opening stem for honest autoregressive continuation (`0` canned answers!)."""
    s = " ".join(str(clean_prompt or "").strip().split())
    if not s or len(s) > 260:
        return ""
    has_wrapper = bool(_CONTINUATION_WRAPPER_RT_RE.match(s))
    has_ellipsis = s.endswith(("...", "…", "...»", "…»", '..."', '…"'))
    if not (has_wrapper or has_ellipsis):
        return ""
    inner = _CONTINUATION_WRAPPER_RT_RE.sub("", s).strip() if has_wrapper else s
    if len(inner) >= 4 and (
        (inner.startswith("«") and inner.endswith("»"))
        or (inner.startswith('"') and inner.endswith('"'))
    ):
        inner = inner[1:-1].strip()
    if inner.endswith("..."):
        inner = inner[:-3].rstrip()
    elif inner.endswith("…"):
        inner = inner[:-1].rstrip()
    if not inner:
        return ""
    # For two-turn dialogues (`— Turn 1 — Turn 2...`), anchor specifically on the unfinished second turn
    if inner.startswith(("—", "–", "-")) and " — " in inner:
        parts_d = inner.rsplit(" — ", 1)
        second = ("— " + parts_d[1].strip()).strip()
        if len(second) >= 6:
            inner = second
        else:
            return ""
    # Do not anchor empty dashes or bare prompt wrappers
    if len(_re.findall(r"[А-Яа-яЁё]", inner)) < 4:
        return ""
    return inner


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


_TIMER_ACTION_CUE_RT_RE = _re.compile(
    r"(?i)\b(?:таймер\w*|будильник\w*|напомн\w*|засек\w*|засечь|"
    r"(?:постав\w*|завед\w*|включ\w*)\s+(?:мне\s+|пожалуйста\s+)?(?:таймер\w*|будильник\w*|на\s+\d))\b"
)
_COGNITIVE_DURATION_QUESTION_RT_RE = _re.compile(
    r"(?i)\b(?:сколько\s+(?:минут\w*|секунд\w*|час\w*)|за\s+сколько\s+(?:минут\w*|секунд\w*|час\w*|времен\w*)|"
    r"как\s+долго\s+(?:вар\w*|сохн\w*|печ\w*|длит\w*|жар\w*|остыва\w*))\b"
)


def _is_timer_or_reminder_action_prompt_rt(low_prompt: str) -> bool:
    has_explicit_timer_noun = any(k in low_prompt for k in ("таймер", "будильн", "напомн", "засек", "засечь"))
    if _COGNITIVE_DURATION_QUESTION_RT_RE.search(low_prompt) and not has_explicit_timer_noun:
        return False
    return bool(_TIMER_ACTION_CUE_RT_RE.search(low_prompt))


def _extract_prompt_timer_slot(clean_prompt: str) -> tuple[int, str] | None:
    norm = _replace_ru_num_spans(clean_prompt).lower().replace("ё", "е")
    if not _is_timer_or_reminder_action_prompt_rt(norm):
        return None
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
    if not any(k in norm for k in ("громкост", "звук", "потише", "погромче", "убав", "прибав")):
        return None
    m = _re.search(r"\b(\d{1,3})\s*(?:%|процент\w*)", norm)
    if m:
        val = int(m.group(1))
        if 0 <= val <= 100:
            return val
    return None


def _has_action_hint_numeric_slot(clean_prompt: str) -> bool:
    if _extract_prompt_timer_slot(clean_prompt) is not None:
        return True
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
THINK_OPEN_ID = 10
THINK_CLOSE_ID = 11
BYTE_TOKEN_OFFSET = 10
BYTE_TOKEN_OFFSET_V2 = 12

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
SPECIAL_TOKENS_V2: tuple[str, ...] = (
    *SPECIAL_TOKENS_V1,
    "<|think|>",
    "<|/think|>",
)
_SPECIAL_SPLIT_RE_V1 = _re.compile("(" + "|".join(_re.escape(t) for t in SPECIAL_TOKENS_V1) + ")")
_SPECIAL_SPLIT_RE_V2 = _re.compile("(" + "|".join(_re.escape(t) for t in SPECIAL_TOKENS_V2) + ")")
_PRETOKENIZE_RE = _re.compile(r"<\|/?calc\|>| ?[А-Яа-яЁёA-Za-z]+| ?[0-9]{1,3}| ?[^\sА-Яа-яЁёA-Za-z0-9]+|\s+")
_CYR_CHAR_RE = _re.compile(r"[А-Яа-яЁё]")
_DIGIT_CHAR_RE = _re.compile(r"[0-9]")


class _RuntimeBpeTokenizer:
    """Self-contained runtime reader for `SkynetSeedTokenizerV1` `tokenizer.json` (`v0.1` `4096/8192` & `v0.2` `12288+`)."""

    def __init__(self, doc: dict) -> None:
        self.vocab_size = int(doc.get("vocab_size") or 4096)
        raw_sp = doc.get("special_tokens")
        if isinstance(raw_sp, list) and len(raw_sp) in (len(SPECIAL_TOKENS_V1), len(SPECIAL_TOKENS_V2)):
            eff_sp = tuple(str(t) for t in raw_sp)
        elif self.vocab_size >= 12288:
            eff_sp = SPECIAL_TOKENS_V2
        else:
            eff_sp = SPECIAL_TOKENS_V1

        self.special_tokens: tuple[str, ...] = eff_sp
        self.byte_token_offset: int = len(eff_sp)
        self.special_to_id: dict[str, int] = {tok: idx for idx, tok in enumerate(eff_sp)}
        self.id_to_special: dict[int, str] = {idx: tok for idx, tok in enumerate(eff_sp)}
        self.think_open_id: int | None = self.special_to_id.get("<|think|>")
        self.think_close_id: int | None = self.special_to_id.get("<|/think|>")
        self._special_split_re = _SPECIAL_SPLIT_RE_V2 if eff_sp == SPECIAL_TOKENS_V2 else _SPECIAL_SPLIT_RE_V1

        offset = self.byte_token_offset
        token_bytes: list[bytes] = [b""] * offset + [bytes([b]) for b in range(256)]
        merge_ranks: dict[tuple[int, int], tuple[int, int]] = {}
        for rank, pair in enumerate(doc.get("merges") or ()):
            a, b = int(pair[0]), int(pair[1])
            new_id = len(token_bytes)
            token_bytes.append(token_bytes[a] + token_bytes[b])
            merge_ranks[(a, b)] = (rank, new_id)
        self._token_bytes = tuple(token_bytes)
        self._merge_ranks = merge_ranks
        self._cache: dict[bytes, tuple[int, ...]] = {}

        # Precompute lowercase decoded strings, mid-word digit-Cyrillic glue sets & `.Слово` punct-letter glue sets (< 2 ms)
        low_strs: list[str] = [""] * offset
        mixed_dc: list[int] = []
        internal_punct_alpha: list[int] = []
        ends_digit: set[int] = set()
        ends_cyr: set[int] = set()
        ends_punct: set[int] = set()
        nospace_cyr_start: list[int] = []
        nospace_digit_start: list[int] = []
        nospace_alpha_start: list[int] = []
        space_lower_cyr_start: list[int] = []
        nospace_lower_cyr_start: list[int] = []
        word_boundary_ids: list[int] = [EOS_ID]
        content_token_ids: set[int] = set()
        punct_alpha_re = _re.compile(r"[.!?,;:][А-Яа-яЁёA-Za-z]")
        alpha_char_re = _re.compile(r"[А-Яа-яЁёA-Za-z]")
        alnum_char_re = _re.compile(r"[А-Яа-яЁёA-Za-z0-9]")
        for tid in range(offset, len(token_bytes)):
            tb = token_bytes[tid]
            s_dec = tb.decode("utf-8", errors="ignore")
            low_strs.append(s_dec.lower().replace("ё", "е"))
            if not s_dec:
                continue
            if alnum_char_re.search(s_dec):
                content_token_ids.add(tid)
            s_nosp = s_dec.strip()
            if s_nosp and (" " not in s_nosp) and _DIGIT_CHAR_RE.search(s_nosp) and _CYR_CHAR_RE.search(s_nosp):
                mixed_dc.append(tid)
            if punct_alpha_re.search(s_dec):
                internal_punct_alpha.append(tid)
            last_ch = s_dec[-1]
            if "0" <= last_ch <= "9":
                ends_digit.add(tid)
            elif _CYR_CHAR_RE.match(last_ch):
                ends_cyr.add(tid)
            elif last_ch in ".!?,;:":
                ends_punct.add(tid)
            first_ch = s_dec[0]
            if first_ch.isspace() or first_ch in ".!?,;:—–-)»\"'":
                word_boundary_ids.append(tid)
            if first_ch == " " and len(s_dec) >= 2 and ("а" <= s_dec[1] <= "я" or s_dec[1] == "ё"):
                space_lower_cyr_start.append(tid)
            if _CYR_CHAR_RE.match(first_ch):
                nospace_cyr_start.append(tid)
                nospace_alpha_start.append(tid)
                if "а" <= first_ch <= "я" or first_ch == "ё":
                    nospace_lower_cyr_start.append(tid)
            elif alpha_char_re.match(first_ch):
                nospace_alpha_start.append(tid)
            elif "0" <= first_ch <= "9":
                nospace_digit_start.append(tid)

        self._token_low_str: tuple[str, ...] = tuple(low_strs)
        self._mixed_digit_cyr_ids: tuple[int, ...] = tuple(mixed_dc)
        self._internal_punct_alpha_ids: tuple[int, ...] = tuple(internal_punct_alpha)
        self._ends_with_digit_ids: frozenset[int] = frozenset(ends_digit)
        self._ends_with_cyr_ids: frozenset[int] = frozenset(ends_cyr)
        self._ends_with_punct_ids: frozenset[int] = frozenset(ends_punct)
        self._nospace_cyr_start_ids: tuple[int, ...] = tuple(nospace_cyr_start)
        self._nospace_digit_start_ids: tuple[int, ...] = tuple(nospace_digit_start)
        self._nospace_alpha_start_ids: tuple[int, ...] = tuple(nospace_alpha_start)
        self._space_lower_cyr_start_ids: tuple[int, ...] = tuple(space_lower_cyr_start)
        self._nospace_lower_cyr_start_ids: tuple[int, ...] = tuple(nospace_lower_cyr_start)
        self._word_boundary_ids: tuple[int, ...] = tuple(word_boundary_ids)
        self._content_token_ids: frozenset[int] = frozenset(content_token_ids)

    @classmethod
    def load(cls, path: Path) -> "_RuntimeBpeTokenizer":
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def _encode_chunk(self, raw_b: bytes) -> tuple[int, ...]:
        offset = self.byte_token_offset
        if not raw_b:
            return ()
        if len(raw_b) == 1:
            return (raw_b[0] + offset,)
        hit = self._cache.get(raw_b)
        if hit is not None:
            return hit
        ids = [b + offset for b in raw_b]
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
        sp_map = self.special_to_id
        for seg in self._special_split_re.split(str(text or "")):
            if not seg:
                continue
            sp = sp_map.get(seg)
            if sp is not None:
                out.append(sp)
            else:
                for piece in _PRETOKENIZE_RE.findall(seg):
                    out.extend(self._encode_chunk(piece.encode("utf-8")))
        return out

    def token_to_bytes(self, tid: int) -> bytes:
        t = int(tid)
        offset = self.byte_token_offset
        if 0 <= t < offset:
            return self.id_to_special[t].encode("utf-8")
        if offset <= t < len(self._token_bytes):
            return self._token_bytes[t]
        return bytes([32 + (t % 95)])


class _SeedStreamFilter:
    """Separates `<|intent|>...<|/intent|><|assistant|>`, `<|think|>...<|/think|>`, and `<|calc|>` from visible deltas."""

    def __init__(self, tok: _RuntimeBpeTokenizer) -> None:
        self.tok = tok
        self._in_intent = True
        self._in_think = False
        self._saw_assistant = False
        self._intent_buf = bytearray()
        self._think_buf = bytearray()
        self._think_parts: list[str] = []
        self._vis_buf = bytearray()
        self.predicted_intent: str = ""
        self._emitted_any = False
        self._calc_hold: str = ""

    @property
    def in_think(self) -> bool:
        return self._in_think

    @property
    def thinking_text(self) -> str:
        return "".join(self._think_parts).strip()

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

    def _strip_inline_tags_stream(self, chunk: str, *, final: bool = False) -> str:
        if not chunk and not self._calc_hold:
            return ""
        buf = self._calc_hold + chunk
        self._calc_hold = ""
        for m_th in _THINK_BLOCK_EXTRACT_RE.finditer(buf):
            inner_th = m_th.group(1).strip()
            if inner_th:
                self._think_parts.append(inner_th)
        buf = _THINK_BLOCK_EXTRACT_RE.sub("", buf)
        buf = _CALC_BLOCK_STRIP_RE.sub("", buf)
        if not final:
            for open_tok in (CALC_OPEN_TOKEN, THINK_OPEN_TOKEN):
                oi = buf.find(open_tok)
                if oi >= 0:
                    emit = buf[:oi]
                    self._calc_hold = buf[oi:]
                    if len(self._calc_hold) > 260:
                        emit += (
                            self._calc_hold.replace(CALC_OPEN_TOKEN, "")
                            .replace(CALC_CLOSE_TOKEN, "")
                            .replace(THINK_OPEN_TOKEN, "")
                            .replace(THINK_CLOSE_TOKEN, "")
                        )
                        self._calc_hold = ""
                    return emit
            for tag in (CALC_OPEN_TOKEN, CALC_CLOSE_TOKEN, THINK_OPEN_TOKEN, THINK_CLOSE_TOKEN):
                for plen in range(len(tag) - 1, 1, -1):
                    if buf.endswith(tag[:plen]):
                        self._calc_hold = buf[-plen:]
                        return buf[:-plen]
        return (
            buf.replace(CALC_OPEN_TOKEN, "")
            .replace(CALC_CLOSE_TOKEN, "")
            .replace(THINK_OPEN_TOKEN, "")
            .replace(THINK_CLOSE_TOKEN, "")
        )

    def feed(self, tid: int) -> tuple[str | None, str, str]:
        t = int(tid)
        if t in (PAD_ID, BOS_ID, EOS_ID, SYSTEM_ID, USER_ID):
            return (None, "", "")
        if t == INTENT_OPEN_ID:
            if not self._saw_assistant and not self.predicted_intent:
                self._in_intent = True
            return (None, "", "")
        if t == INTENT_CLOSE_ID:
            if self._in_intent:
                self._in_intent = False
                self.predicted_intent = bytes(self._intent_buf).decode("utf-8", errors="replace").strip()
                self._intent_buf.clear()
                return (self.predicted_intent, "", "")
            return (None, "", "")
        if t == ASSISTANT_ID:
            if self._in_intent:
                self._in_intent = False
                raw_it = bytes(self._intent_buf).decode("utf-8", errors="replace").strip()
                self._intent_buf.clear()
                if raw_it and not self.predicted_intent:
                    self.predicted_intent = raw_it
                    self._saw_assistant = True
                    return (raw_it, "", "")
            self._saw_assistant = True
            return (None, "", "")
        if self.tok.think_open_id is not None and t == self.tok.think_open_id:
            if not self._in_intent:
                self._in_think = True
            return (None, "", "")
        if self.tok.think_close_id is not None and t == self.tok.think_close_id:
            th_d = ""
            if self._in_think:
                self._in_think = False
                if self._think_buf:
                    th_d = bytes(self._think_buf).decode("utf-8", errors="replace")
                    self._think_buf.clear()
                    if th_d:
                        self._think_parts.append(th_d)
            return (None, "", th_d)
        if t == CODE_OPEN_ID:
            if self._in_think:
                self._think_buf.extend(b"\n```python\n")
                th_c = self._pop_utf8(self._think_buf)
                if th_c:
                    self._think_parts.append(th_c)
                return (None, "", th_c)
            self._vis_buf.extend(b"\n```python\n")
            return (None, self._strip_inline_tags_stream(self._pop_utf8(self._vis_buf)), "")
        if t == CODE_CLOSE_ID:
            if self._in_think:
                self._think_buf.extend(b"\n```\n")
                th_c = self._pop_utf8(self._think_buf)
                if th_c:
                    self._think_parts.append(th_c)
                return (None, "", th_c)
            self._vis_buf.extend(b"\n```\n")
            return (None, self._strip_inline_tags_stream(self._pop_utf8(self._vis_buf)), "")

        rb = self.tok.token_to_bytes(t)
        if self._in_intent:
            self._intent_buf.extend(rb)
            if len(self._intent_buf) > 64:
                self._in_intent = False
                self._vis_buf.extend(self._intent_buf)
                self._intent_buf.clear()
                return (None, self._strip_inline_tags_stream(self._pop_utf8(self._vis_buf)), "")
            return (None, "", "")

        if self._in_think:
            self._think_buf.extend(rb)
            th_d = self._pop_utf8(self._think_buf)
            if th_d:
                self._think_parts.append(th_d)
            if sum(len(x) for x in self._think_parts) > 360:
                self._in_think = False
            return (None, "", th_d)

        self._vis_buf.extend(rb)
        d = self._strip_inline_tags_stream(self._pop_utf8(self._vis_buf))
        if not self._emitted_any and d:
            d = d.lstrip()
            if d:
                self._emitted_any = True
        return (None, d, "")

    def flush(self) -> str:
        if self._in_intent and self._intent_buf:
            self._vis_buf.extend(self._intent_buf)
            self._intent_buf.clear()
            self._in_intent = False
        if self._in_think:
            if self._think_buf:
                th_tail = bytes(self._think_buf).decode("utf-8", errors="replace")
                self._think_buf.clear()
                if th_tail:
                    self._think_parts.append(th_tail)
            self._in_think = False
        rem_utf8 = ""
        if self._vis_buf:
            rem_utf8 = bytes(self._vis_buf).decode("utf-8", errors="replace")
            self._vis_buf.clear()
        rem = self._strip_inline_tags_stream(rem_utf8, final=True)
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
    vocab_size: int = 16384
    d_model: int = 576
    n_layers: int = 10
    n_heads: int = 9
    n_kv_heads: int = 3
    d_ff: int = 1536
    max_seq_len: int = 384
    rope_theta: float = 10000.0
    norm_eps: float = 1e-6
    tie_word_embeddings: bool = True
    dropout: float = 0.08

    @property
    def ffn_dim(self) -> int:
        return self.d_ff


def _seed_version_tag_rt(vocab_size: int, d_model: int = 0) -> str:
    vs = int(vocab_size or 0)
    dm = int(d_model or 0)
    if vs >= 16384 or dm >= 576:
        return "v0.3"
    if vs >= 8192 or dm >= 512:
        return "v0.2"
    return "v0.1"


def _make_seed_config_for_vocab(vocab_size: int, raw_cfg: dict | None = None) -> SeedModelConfig:
    vs = int(vocab_size or 16384)
    if isinstance(raw_cfg, dict) and raw_cfg:
        eff_vs = int(raw_cfg.get("vocab_size") or vs)
        base = _make_seed_config_for_vocab(eff_vs, raw_cfg=None)
        merged = asdict(base)
        if "ffn_dim" in raw_cfg and "d_ff" not in raw_cfg:
            merged["d_ff"] = int(raw_cfg["ffn_dim"])
        for k in SeedModelConfig.__dataclass_fields__:
            if k in raw_cfg and raw_cfg[k] is not None:
                merged[k] = raw_cfg[k]
        return SeedModelConfig(**merged)
    if vs >= 16384:
        return SeedModelConfig(
            vocab_size=vs,
            d_model=576,
            n_layers=10,
            n_heads=9,
            n_kv_heads=3,
            d_ff=1536,
            max_seq_len=384,
            dropout=0.08,
        )
    if vs >= 12288:
        return SeedModelConfig(
            vocab_size=vs,
            d_model=512,
            n_layers=8,
            n_heads=8,
            n_kv_heads=4,
            d_ff=1408,
            max_seq_len=384,
            dropout=0.08,
        )
    return SeedModelConfig(
        vocab_size=vs,
        d_model=384,
        n_layers=6,
        n_heads=6,
        n_kv_heads=2,
        d_ff=1024,
        max_seq_len=320,
        dropout=0.08,
    )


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
        # Armor 3: always guard embedding indices on device so CUDA device-side assert is impossible!
        safe_ids = torch.where(
            (input_ids >= 0) & (input_ids < self.cfg.vocab_size),
            input_ids,
            PAD_ID,
        )
        x = self.tok_emb(safe_ids)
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
            safe_labels = torch.where(
                (labels >= 0) & (labels < logits.size(-1)),
                labels,
                -100,
            )
            loss = F.cross_entropy(
                logits.float().view(-1, logits.size(-1)),
                safe_labels.view(-1),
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


def _compute_curriculum_fingerprint(lessons: list[dict], pretrain_texts: list[str] | None = None) -> str:
    h = hashlib.sha256()
    h.update(f"n={len(lessons)}\n".encode("utf-8"))
    for row in lessons:
        key = str(row.get("sha256") or f"{row.get('user_text')}|{row.get('intent_tag')}|{row.get('assistant_text')}")
        h.update((key + "\n").encode("utf-8"))
    if pretrain_texts:
        h.update(f"pt={len(pretrain_texts)}\n".encode("utf-8"))
        for pt_s in pretrain_texts:
            h.update((pt_s + "\n").encode("utf-8"))
    return h.hexdigest()[:16]


def _split_think_prefix_runtime(assistant_text: str) -> tuple[str, str]:
    s = str(assistant_text or "").strip()
    m = _THINK_PREFIX_SPLIT_RE.match(s)
    if m:
        return (m.group(1).strip(), m.group(2).strip())
    return ("", s)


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
        elif it in ("instruction.format_logic", "knowledge.time_calendar"):
            wd_res = _solve_weekday_shift_ru(u)
            if wd_res is not None and wd_res.get("ok"):
                ctag = str(wd_res["calc_tag"])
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
            calc_fmt = _solve_neuro_symbolic_math_ru(u)
            if calc_fmt is not None and calc_fmt.ok and calc_fmt.kind in ("mass_equal", "mass_diff", "process_parallel", "process_sequential", "process_capacity_batches"):
                ctag = calc_fmt.format_calc_tag()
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
        elif it == "reasoning.context_memory":
            tr_res = _solve_transitive_chain_ru(u)
            if tr_res is not None and tr_res.get("ok"):
                ctag = str(tr_res["calc_tag"])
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

        if it not in ("language.text_continuation", "instruction.format_logic"):
            th_part, vis_part = _split_think_prefix_runtime(a)
            vis_masc = _adapt_fem_to_masc_ru(vis_part)
            if vis_masc != vis_part:
                th_prefix = f"{THINK_OPEN_TOKEN}{th_part}{THINK_CLOSE_TOKEN}" if th_part else ""
                expanded.append({"user_text": u, "intent_tag": it, "assistant_text": a, "system_tag": "голос:ж"})
                expanded.append({"user_text": u, "intent_tag": it, "assistant_text": th_prefix + vis_masc, "system_tag": "голос:м"})
                continue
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


def _encode_pretrain_texts_rt(
    texts: list[str],
    tok: _RuntimeBpeTokenizer,
    max_seq_len: int,
) -> list[tuple[list[int], list[int]]]:
    """Encode Phase-1 Pre-training prose `<|bos|>{text}<|eos|>` with full Causal LM loss across ALL tokens (`0` `-100` mask)."""
    pairs: list[tuple[list[int], list[int]]] = []
    for raw in texts:
        s = str(raw or "").strip()
        if not s:
            continue
        ids = tok.encode(f"<|bos|>{s}<|eos|>")
        if len(ids) > max_seq_len:
            ids = ids[: max_seq_len - 1] + [EOS_ID]
        if len(ids) < 6:
            continue
        pairs.append((ids[:-1], ids[1:]))
    return pairs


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
        self._best_val_state_cpu: dict[str, Any] | None = None
        self.curriculum_fingerprint: str = ""
        self.trained_dual_gender: bool = False
        self.auto_healed_step0: bool = False
        self.model_label: str = "Skynet-Seed v0.3"
        self.badge_label: str = "Skynet-Seed v0.3 · Своя сеть"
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
        self._known_ru_words: frozenset[str] = _load_known_ru_words_rt(self.seed_dir)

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
        self._known_ru_words = _load_known_ru_words_rt(self.seed_dir)
        self.auto_healed_step0 = False
        ckpt = torch.load(str(w_path), map_location="cpu", weights_only=True)
        raw_cfg = ckpt.get("config") if isinstance(ckpt, dict) else None
        if not isinstance(raw_cfg, dict) and isinstance(mdoc.get("config"), dict):
            raw_cfg = mdoc.get("config")
        if isinstance(raw_cfg, dict):
            self.cfg = _make_seed_config_for_vocab(self.tokenizer.vocab_size, raw_cfg=raw_cfg)
        else:
            self.cfg = _make_seed_config_for_vocab(self.tokenizer.vocab_size)

        # Armor 2: Auto-heal stale `milestones/step_000000.pt` (e.g. vocab_size=4096 from 0.9.44 next to 8192/12288)
        # without losing any trained checkpoints in the owner's nursery!
        if w_path.name == "step_000000.pt" and int(self.cfg.vocab_size) != int(self.tokenizer.vocab_size):
            man_cfg_raw = mdoc.get("config") if isinstance(mdoc.get("config"), dict) else None
            if isinstance(man_cfg_raw, dict):
                man_cfg_copy = dict(man_cfg_raw)
                man_cfg_copy["vocab_size"] = int(self.tokenizer.vocab_size)
                healed_cfg = _make_seed_config_for_vocab(self.tokenizer.vocab_size, raw_cfg=man_cfg_copy)
            else:
                healed_cfg = _make_seed_config_for_vocab(self.tokenizer.vocab_size)
            healed_model = SkynetSeedTransformerV1(healed_cfg)
            healed_model.init_from_scratch(seed=20261230)
            fp16_heal = {k: v.detach().to(device="cpu", dtype=torch.float16) for k, v in healed_model.state_dict().items()}
            init_l = round(float(mdoc.get("loss_initial") or 9.4), 4)
            init_vl = round(float(mdoc.get("val_loss_initial") or init_l), 4)
            heal_payload = {
                "schema": "skynet-seed-pt-v1",
                "config": asdict(healed_cfg),
                "step": 0,
                "tokens_seen": 0,
                "loss_initial": init_l,
                "loss_current": init_l,
                "val_loss_initial": init_vl,
                "val_loss_current": init_vl,
                "best_val_loss": init_vl,
                "val_stall_streak": 0,
                "auto_stopped_overfit_guard": False,
                "curriculum_fingerprint": str(mdoc.get("curriculum_fingerprint") or ""),
                "trained_dual_gender": bool(mdoc.get("trained_dual_gender", True)),
                "auto_healed_from_vocab_size": int(self.cfg.vocab_size),
                "state_dict": fp16_heal,
            }
            buf_h = io.BytesIO()
            torch.save(heal_payload, buf_h)
            w_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_h = w_path.with_name(f".{w_path.name}.{os.getpid()}.heal.tmp")
            tmp_h.write_bytes(buf_h.getvalue())
            os.replace(tmp_h, w_path)
            ckpt = heal_payload
            self.cfg = healed_cfg
            self.auto_healed_step0 = True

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

    def _load_pretrain_texts(self) -> list[str]:
        pt_path = self.seed_dir / "pretrain_corpus.jsonl"
        out: list[str] = []
        if pt_path.is_file():
            for ln in pt_path.read_text(encoding="utf-8").splitlines():
                s = ln.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                    txt = str(obj.get("text") if isinstance(obj, dict) else obj).strip()
                except Exception:
                    txt = s
                if txt:
                    out.append(txt)
        return out

    def _get_cached_dataset_bundle(
        self,
    ) -> tuple[
        list[dict],
        list[dict],
        str,
        list[tuple[list[int], list[int]]],
        list[tuple[list[int], list[int]]],
        list[tuple[list[int], list[int]]],
    ]:
        assert self.tokenizer is not None
        curr_path = self.seed_dir / "curriculum_cache.jsonl"
        teacher_path = self.seed_dir / "teacher_lessons.jsonl"
        pretrain_path = self.seed_dir / "pretrain_corpus.jsonl"
        probes_path = self.seed_dir / "benchmark_probes.json"
        c_st = curr_path.stat() if curr_path.is_file() else None
        t_st = teacher_path.stat() if teacher_path.is_file() else None
        pt_st = pretrain_path.stat() if pretrain_path.is_file() else None
        p_st = probes_path.stat() if probes_path.is_file() else None
        cache_key = (
            (c_st.st_mtime_ns, c_st.st_size) if c_st else None,
            (t_st.st_mtime_ns, t_st.st_size) if t_st else None,
            (pt_st.st_mtime_ns, pt_st.st_size) if pt_st else None,
            (p_st.st_mtime_ns, p_st.st_size) if p_st else None,
            id(self.tokenizer),
            self.cfg.max_seq_len,
        )
        if self._dataset_cache_key == cache_key and self._dataset_cache_val is not None:
            return self._dataset_cache_val  # type: ignore[return-value]
        lessons, probes = self._load_lessons_and_probes()
        pretrain_texts = self._load_pretrain_texts()
        fp = _compute_curriculum_fingerprint(lessons, pretrain_texts=pretrain_texts)
        train_pairs, val_pairs = _prepare_stratified_train_val_pairs(lessons, self.tokenizer, self.cfg.max_seq_len)
        pretrain_pairs = _encode_pretrain_texts_rt(pretrain_texts, self.tokenizer, self.cfg.max_seq_len)
        bundle = (lessons, probes, fp, train_pairs, val_pairs, pretrain_pairs)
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
        max_new_tokens: int = 160,
        temperature: float = 0.0,
        top_p: float = 0.90,
        repeat_penalty: float = 1.03,
        no_repeat_ngram_size: int = 6,
        voice_gender: str = "",
        allow_calc: bool = True,
        allow_shield: bool = True,
        on_delta=None,
        on_intent=None,
        on_think=None,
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
        wd_res = (
            _solve_weekday_shift_ru(clean_prompt)
            if (allow_calc and self.step > 0 and not calc_used)
            else None
        )
        tr_res = (
            _solve_transitive_chain_ru(clean_prompt)
            if (allow_calc and self.step > 0 and not calc_used and wd_res is None)
            else None
        )
        grounding = (
            _extract_prompt_grounding_rt(clean_prompt)
            if (self.step > 0 and not calc_used and wd_res is None and tr_res is None)
            else None
        )
        neg_stems = _extract_negative_stems_runtime(clean_prompt) if self.step > 0 else ()
        tok_lows_all = self.tokenizer._token_low_str
        grounding_boost_t: torch.Tensor | None = None
        grounding_boost_val: float = 1.30
        if grounding is not None:
            grounding_boost_val = min(1.4, max(0.0, float(grounding.get("boost_weight") or 1.30)))  # type: ignore[arg-type]
            boost_ids_set: set[int] = set()
            stem_prefixes: list[str] = []
            for bs in grounding.get("boost_strings") or ():  # type: ignore[union-attr]
                w_bs = str(bs).strip().lower().replace("ё", "е")
                if len(w_bs) >= 4 and w_bs not in _PROMPT_GROUNDING_STOPWORDS_RT:
                    st_p = (
                        w_bs[:-2]
                        if (len(w_bs) >= 6 and w_bs.endswith(("ой", "ей", "ую", "юю", "ом", "ем", "ых", "их")))
                        else (w_bs[:-1] if w_bs[-1] in "аеиоуыэюяйь" else w_bs)
                    )
                    if len(st_p) >= 3:
                        stem_prefixes.append(" " + st_p)
                for bid in self.tokenizer.encode(str(bs)):
                    if bid >= self.tokenizer.byte_token_offset:
                        t_clean = tok_lows_all[int(bid)].strip()
                        if (
                            len(_CYR_CHAR_RE.findall(t_clean)) >= 4
                            and t_clean not in _PROMPT_GROUNDING_STOPWORDS_RT
                            and not (neg_stems and any(ns in t_clean for ns in neg_stems))
                        ):
                            boost_ids_set.add(int(bid))
            if stem_prefixes:
                stem_tup = tuple(dict.fromkeys(stem_prefixes))
                cap_stem_tup = tuple(dict.fromkeys(sp.lstrip() for sp in stem_prefixes if sp.lstrip()))
                tok_bytes_all = self.tokenizer._token_bytes
                for tid_v in range(self.tokenizer.byte_token_offset, len(tok_lows_all)):
                    tl_v = tok_lows_all[tid_v]
                    matched_stem = tl_v.startswith(stem_tup) or (
                        bool(cap_stem_tup)
                        and tl_v.startswith(cap_stem_tup)
                        and tok_bytes_all[tid_v].decode("utf-8", errors="ignore")[:1].isupper()
                    )
                    if matched_stem:
                        tc_v = tl_v.strip()
                        if (
                            len(_CYR_CHAR_RE.findall(tc_v)) >= 4
                            and tc_v.isalpha()
                            and tc_v not in _PROMPT_GROUNDING_STOPWORDS_RT
                            and not (neg_stems and any(ns in tc_v for ns in neg_stems))
                        ):
                            boost_ids_set.add(tid_v)
            if boost_ids_set:
                grounding_boost_t = torch.tensor(sorted(boost_ids_set), dtype=torch.long, device=self.device)
        prompt_user_token_ids: set[int] = (
            {
                int(tid)
                for tid in (*self.tokenizer.encode(clean_prompt), *self.tokenizer.encode(" " + clean_prompt))
                if int(tid) >= self.tokenizer.byte_token_offset
                and len(_CYR_CHAR_RE.findall(tok_lows_all[int(tid)].strip())) >= 4
                and tok_lows_all[int(tid)].strip() not in _PROMPT_GROUNDING_STOPWORDS_RT
            }
            if clean_prompt
            else set()
        )
        prompt_known_words: frozenset[str] = _extract_prompt_known_words_rt(clean_prompt)
        symbolic_used = bool(calc_used or (wd_res is not None) or (tr_res is not None))
        has_num_slot = bool(self.step > 0 and (not symbolic_used) and _has_action_hint_numeric_slot(clean_prompt))

        # Multi-Word Negative Constraint Masking (`1..8` banned words -> root stems + consonant alternations -> `-1e9`)
        static_neg_idx_t: torch.Tensor | None = None
        if neg_stems:
            tok_lows = self.tokenizer._token_low_str
            neg_ids = [
                tid
                for tid in range(self.tokenizer.byte_token_offset, len(tok_lows))
                if tok_lows[tid] and any(st in tok_lows[tid] for st in neg_stems)
            ]
            if neg_ids:
                static_neg_idx_t = torch.tensor(neg_ids, dtype=torch.long, device=self.device)

        # Mid-word Digit+Cyrillic glue ban tensors (`self.step > 0`, active outside `<|code|>`)
        mixed_dc_t = (
            torch.tensor(self.tokenizer._mixed_digit_cyr_ids, dtype=torch.long, device=self.device)
            if (self.step > 0 and self.tokenizer._mixed_digit_cyr_ids)
            else None
        )
        nospace_cyr_t = (
            torch.tensor(self.tokenizer._nospace_cyr_start_ids, dtype=torch.long, device=self.device)
            if (self.step > 0 and self.tokenizer._nospace_cyr_start_ids)
            else None
        )
        nospace_dig_t = (
            torch.tensor(self.tokenizer._nospace_digit_start_ids, dtype=torch.long, device=self.device)
            if (self.step > 0 and self.tokenizer._nospace_digit_start_ids)
            else None
        )
        internal_pa_t = (
            torch.tensor(self.tokenizer._internal_punct_alpha_ids, dtype=torch.long, device=self.device)
            if (self.step > 0 and self.tokenizer._internal_punct_alpha_ids)
            else None
        )
        nospace_alpha_t = (
            torch.tensor(self.tokenizer._nospace_alpha_start_ids, dtype=torch.long, device=self.device)
            if (self.step > 0 and self.tokenizer._nospace_alpha_start_ids)
            else None
        )
        space_low_cyr_t = (
            torch.tensor(self.tokenizer._space_lower_cyr_start_ids, dtype=torch.long, device=self.device)
            if (self.step > 0 and self.tokenizer._space_lower_cyr_start_ids)
            else None
        )
        nospace_low_cyr_t = (
            torch.tensor(self.tokenizer._nospace_lower_cyr_start_ids, dtype=torch.long, device=self.device)
            if (self.step > 0 and self.tokenizer._nospace_lower_cyr_start_ids)
            else None
        )
        boundary_ids_t = (
            torch.tensor(self.tokenizer._word_boundary_ids, dtype=torch.long, device=self.device)
            if (self.step > 0 and self.tokenizer._word_boundary_ids)
            else None
        )

        # Build prefix conditioning (`<|system|>голос:ж/м` + `<|calc|>...<|/calc|>` on dual-gender/0.9.45+ models;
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
            elif wd_res is not None:
                sys_tags.append(str(wd_res["calc_tag"]))
            elif tr_res is not None:
                sys_tags.append(str(tr_res["calc_tag"]))
        sys_block = f"<|system|>{' '.join(sys_tags)}" if sys_tags else ""
        prefix_str = f"<|bos|>{sys_block}<|user|>{clean_prompt}<|intent|>"

        prompt_ids = self.tokenizer.encode(prefix_str)
        max_prompt = max(32, self.cfg.max_seq_len - 64)
        if len(prompt_ids) > max_prompt:
            prompt_ids = [BOS_ID, USER_ID] + prompt_ids[-(max_prompt - 3) : -1] + [INTENT_OPEN_ID]

        eff_max = max(8, min(int(max_new_tokens), self.cfg.max_seq_len - len(prompt_ids)))
        filt = _SeedStreamFilter(self.tokenizer)
        generated_ids: list[int] = []
        ans_content_ids: list[int] = []
        vis_raw_bytes = bytearray()
        content_step_metrics: list[tuple[float, float, int]] = []
        saw_assistant = False
        in_code_block = False
        shield_triggered = False
        truncated_by_shield = False
        think_tok_count = 0
        think_closed_once = False
        anchor_content_len = 0
        anchor_applied = False
        continuation_anchor_cand = (
            _extract_continuation_anchor_rt(clean_prompt)
            if (self.step > 0 and (not symbolic_used) and (not neg_stems))
            else ""
        )
        is_numbered_list_req = bool(self.step > 0 and "нумерованный список" in clean_prompt.lower())
        has_strict_comma_or_compress = bool(
            self.step > 0
            and (
                ("через запятую" in clean_prompt.lower())
                or bool(_COMPRESS_LIMIT_RE.search(clean_prompt))
            )
        )
        has_strict_fmt = bool(has_strict_comma_or_compress or is_numbered_list_req)
        shield_gate_active = bool(
            allow_shield
            and self.step >= 200
            and (not symbolic_used)
            and (not has_num_slot)
            and (not has_strict_comma_or_compress)
        )
        lexical_oov_shield_active = bool(
            allow_shield
            and self.step >= 200
            and (not symbolic_used)
            and len(self._known_ru_words) >= 500
        )
        vis_parts: list[str] = []
        emitted_stream_len: int = 0
        cancelled = False
        defer_deltas = bool(
            symbolic_used
            or has_num_slot
            or has_strict_fmt
            or (grounding is not None)
            or (is_male_req and not self.trained_dual_gender)
        )
        ngram_n = max(0, int(no_repeat_ngram_size))
        byte_offset = self.tokenizer.byte_token_offset
        think_open_id = self.tokenizer.think_open_id
        think_close_id = self.tokenizer.think_close_id

        cur_input = torch.tensor([prompt_ids], dtype=torch.long, device=self.device)
        past_kvs = None
        cur_pos = 0

        try:
            for _step_i in range(eff_max):
                if self._cancel_event.is_set() or cur_pos >= self.cfg.max_seq_len - 1:
                    cancelled = self._cancel_event.is_set()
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
                raw_next_logits = logits[0, -1, : self.cfg.vocab_size].float()
                next_logits = raw_next_logits.clone()

                # `<|think|>` Zero-Empty-Response Armor:
                # 1) Never allow EOS inside `<|think|>` or before at least 1 visible token is emitted;
                # 2) Force `<|/think|>` if thought reaches 48 tokens without closing;
                # 3) Mask re-opening `<|think|>` after `<|/think|>` has closed once.
                if filt.in_think:
                    next_logits[EOS_ID] = -1e9
                elif (not saw_assistant) or (len(ans_content_ids) == 0 and _step_i < eff_max - 2):
                    next_logits[EOS_ID] = -1e9
                elif anchor_applied and (len(ans_content_ids) < anchor_content_len + 2) and _step_i < eff_max - 2:
                    next_logits[EOS_ID] = -1e9
                elif is_numbered_list_req and len(ans_content_ids) < 26 and ("3." not in "".join(vis_parts)):
                    next_logits[EOS_ID] = -1e9
                if think_closed_once and think_open_id is not None and 0 <= think_open_id < next_logits.shape[0]:
                    next_logits[think_open_id] = -1e9

                if filt.in_think and think_tok_count >= 48 and think_close_id is not None:
                    next_id = int(think_close_id)
                    think_closed_once = True
                    now_t = time.perf_counter()
                    if first_any_t is None:
                        first_any_t = now_t
                    generated_ids.append(next_id)
                    _ni, _vd, th_forced = filt.feed(next_id)
                    if th_forced and on_think is not None:
                        on_think(th_forced)
                    cur_input = torch.tensor([[next_id]], dtype=torch.long, device=self.device)
                    continue

                # Compute unpenalized probability distribution over allowed tokens on every visible step (outside `<|think|>` & `<|code|>`)
                raw_probs: torch.Tensor | None = None
                step_entropy: float = 0.0
                if self.step > 0 and saw_assistant and (not filt.in_think) and (not in_code_block):
                    eval_logits = raw_next_logits.clone()
                    eval_logits[PAD_ID] = -1e9
                    eval_logits[BOS_ID] = -1e9
                    eval_logits[SYSTEM_ID] = -1e9
                    eval_logits[USER_ID] = -1e9
                    if neg_stems and static_neg_idx_t is not None:
                        eval_logits[static_neg_idx_t] = -1e9
                    raw_probs = F.softmax(eval_logits, dim=-1)
                    step_entropy = float(-(raw_probs * raw_probs.clamp_min(1e-12).log()).sum().item())

                # Prompt Entity Grounding soft contextual boost (`<= +1.4`) for `>= 4`-letter entities from `<|user|>` (active in `<|think|>` & first 28 answer tokens)
                if grounding_boost_t is not None and saw_assistant and (not in_code_block) and len(ans_content_ids) < 28:
                    next_logits[grounding_boost_t] = next_logits[grounding_boost_t] + grounding_boost_val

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
                        if 0 <= bid < next_logits.shape[0]:
                            next_logits[bid] = -1e9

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
                if len(ans_content_ids) >= 2 and ans_content_ids[-1] == ans_content_ids[-2]:
                    tb = self.tokenizer.token_to_bytes(ans_content_ids[-1])
                    if tb:
                        ts = tb.decode("utf-8", errors="ignore").strip()
                        if ts and any(ch.isalpha() for ch in ts):
                            next_logits[ans_content_ids[-1]] = -1e9
                # Subword prefix stutter guard (`" сна"` followed by `" снасти"` -> `"сна снасти"`)
                if self.step > 0 and saw_assistant and (not filt.in_think) and (not in_code_block) and ans_content_ids:
                    prev_s_raw = self.tokenizer.token_to_bytes(ans_content_ids[-1]).decode("utf-8", errors="ignore")
                    if prev_s_raw.startswith(" ") and len(prev_s_raw.strip()) >= 2 and prev_s_raw.strip().isalpha():
                        prev_low_p = prev_s_raw.lower().replace("ё", "е")
                        tok_lows_st = self.tokenizer._token_low_str
                        for cand_st_id in torch.topk(next_logits, k=min(16, int(next_logits.shape[0]))).indices.tolist():
                            if cand_st_id >= byte_offset and tok_lows_st[cand_st_id].startswith(prev_low_p):
                                next_logits[cand_st_id] = -1e9

                # 3. Mid-word Digit+Cyrillic glue shield, `.Слово` no-space ban & Continuous Subword-Splice Centaur Ban (`долго`+`ик`, `пробе`+`большая`, `не`+`спти`)
                in_inline_code_span = bool(
                    in_code_block
                    or (filt.predicted_intent == "coding.python_basics")
                )
                if self.step > 0 and saw_assistant and (not in_inline_code_span):
                    if mixed_dc_t is not None:
                        next_logits[mixed_dc_t] = -1e9
                    if (not filt.in_think) and internal_pa_t is not None:
                        next_logits[internal_pa_t] = -1e9
                    if ans_content_ids and (not filt.in_think):
                        prev_tid = ans_content_ids[-1]
                        if prev_tid in self.tokenizer._ends_with_digit_ids and nospace_cyr_t is not None:
                            next_logits[nospace_cyr_t] = -1e9
                        elif prev_tid in self.tokenizer._ends_with_cyr_ids:
                            if nospace_dig_t is not None:
                                next_logits[nospace_dig_t] = -1e9
                            if raw_probs is not None and nospace_cyr_t is not None:
                                sub_p = raw_probs[nospace_cyr_t]
                                best_bound_p = (
                                    float(raw_probs[boundary_ids_t].max().item())
                                    if (boundary_ids_t is not None and boundary_ids_t.numel() > 0)
                                    else 0.0
                                )
                                cur_tail_s = bytes(vis_raw_bytes[-28:]).decode("utf-8", errors="ignore") if vis_raw_bytes else ""
                                m_wstem = _re.search(r"([А-Яа-яЁё]+)$", cur_tail_s)
                                cur_w_low = m_wstem.group(1).lower().replace("ё", "е") if m_wstem else ""
                                stem_has_vowel = bool(cur_w_low and any(ch in "аеиоуыэюя" for ch in cur_w_low))
                                stem_is_complete_word = bool(
                                    len(cur_w_low) >= 3
                                    and (cur_w_low in self._known_ru_words or cur_w_low in prompt_known_words)
                                )
                                cand_sub_mask = sub_p >= 0.002
                                for cand_cid, cand_p_val in zip(
                                    nospace_cyr_t[cand_sub_mask].tolist(),
                                    sub_p[cand_sub_mask].tolist(),
                                ):
                                    cs_l = tok_lows_all[cand_cid]
                                    if not cs_l:
                                        continue
                                    joined_l = cur_w_low + cs_l
                                    # 1) Never allow impossible Russian vowel/sign + `ов` hiatus splices (`Самое`+`ов`, `друзья`+`ов`)
                                    if any(h in joined_l for h in _IMPOSSIBLE_RU_HIATUS_SUBS) and joined_l not in prompt_known_words:
                                        next_logits[cand_cid] = -1e9
                                        continue
                                    # 2) Never allow vowel-less consonant + soft/hard sign centaur fragments (`Б`+`ль` -> `Бль!`)
                                    if (not stem_has_vowel) and ("ь" in cs_l or "ъ" in cs_l) and not any(v in cs_l for v in "аеиоуыэюя"):
                                        next_logits[cand_cid] = -1e9
                                        continue
                                    # 3) If current word is ALREADY a complete valid Russian word (`долго`) and boundary is likely,
                                    #    mask low-prob OOV tail splices (`долго`+`ик` -> `долгоик`) WITHOUT truncating incomplete roots (`осв`)!
                                    if (
                                        stem_is_complete_word
                                        and best_bound_p >= 0.22
                                        and float(cand_p_val) < 0.14
                                        and (not self._known_ru_words or joined_l not in self._known_ru_words)
                                        and joined_l not in prompt_known_words
                                    ):
                                        next_logits[cand_cid] = -1e9
                        if (
                            anchor_applied
                            and len(ans_content_ids) == anchor_content_len
                            and continuation_anchor_cand
                            and continuation_anchor_cand[-1].isalpha()
                            and nospace_alpha_t is not None
                        ):
                            next_logits[nospace_alpha_t] = -1e9
                        if prev_tid in self.tokenizer._ends_with_punct_ids:
                            if nospace_alpha_t is not None:
                                next_logits[nospace_alpha_t] = -1e9
                            if vis_raw_bytes and nospace_dig_t is not None:
                                tail_pd_s = bytes(vis_raw_bytes[-12:]).decode("utf-8", errors="ignore")
                                if _re.search(r"[А-Яа-яЁё][.!?,;:]$", tail_pd_s):
                                    next_logits[nospace_dig_t] = -1e9
                        # Enforce uppercase start of a new Russian sentence after `[а-яё]{3,}[.!?]` (blocks `. осьминог`)
                        if vis_raw_bytes and not is_numbered_list_req and not has_strict_comma_or_compress:
                            tail_sent_s = bytes(vis_raw_bytes[-20:]).decode("utf-8", errors="ignore")
                            if _re.search(r"[а-яё]{3,}[.!?]$", tail_sent_s) and space_low_cyr_t is not None:
                                next_logits[space_low_cyr_t] = -1e9
                            elif _re.search(r"[а-яё]{3,}[.!?] $", tail_sent_s) and nospace_low_cyr_t is not None:
                                next_logits[nospace_low_cyr_t] = -1e9

                # 4. Multi-Word Negative Constraint Masking (`-1e9` on single-token & cross-token subword stem formations)
                if neg_stems and saw_assistant and (not filt.in_think):
                    if static_neg_idx_t is not None:
                        next_logits[static_neg_idx_t] = -1e9
                    if vis_raw_bytes:
                        tail_slice = bytes(vis_raw_bytes[-48:])
                        topk_ids = torch.topk(next_logits, k=min(28, int(next_logits.shape[0]))).indices.tolist()
                        for cand_tid in topk_ids:
                            if cand_tid < byte_offset:
                                continue
                            comb_s = (
                                (tail_slice + self.tokenizer.token_to_bytes(cand_tid))
                                .decode("utf-8", errors="ignore")
                                .lower()
                                .replace("ё", "е")
                            )
                            if any(st in comb_s for st in neg_stems):
                                next_logits[cand_tid] = -1e9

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
                    if temperature <= 0.15:
                        min_p_cut = 0.22 * probs.max()
                        probs = torch.where(probs >= min_p_cut, probs, torch.zeros_like(probs))
                        probs = probs / probs.sum().clamp_min(1e-8)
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

                was_in_think = filt.in_think
                generated_ids.append(next_id)
                if think_close_id is not None and next_id == think_close_id:
                    think_closed_once = True
                if next_id == CODE_OPEN_ID:
                    in_code_block = True
                elif next_id == CODE_CLOSE_ID:
                    in_code_block = False

                vis_idx_before = len(vis_parts)
                new_intent, vis_delta, think_delta = filt.feed(next_id)
                if filt.in_think:
                    think_tok_count += 1
                if new_intent and new_intent == "coding.python_basics":
                    shield_gate_active = False

                if next_id == ASSISTANT_ID:
                    saw_assistant = True
                if new_intent and on_intent is not None:
                    eff_it = "reasoning.basic_math_logic" if calc_used else new_intent
                    on_intent(eff_it)
                if think_delta and on_think is not None:
                    on_think(think_delta)
                if vis_delta:
                    if first_vis_t is None:
                        first_vis_t = now_t
                    vis_parts.append(vis_delta)

                # Honest autoregressive prefix anchoring for `language.text_continuation` (`0` canned answers:
                # feeds ONLY the user's own unfinished stem into KV-cache so `Skynet-Seed` generates the continuation itself!)
                if (
                    next_id == ASSISTANT_ID
                    and (not anchor_applied)
                    and continuation_anchor_cand
                    and (not has_strict_fmt)
                    and filt.predicted_intent == "language.text_continuation"
                ):
                    anchor_ids = [tid for tid in self.tokenizer.encode(continuation_anchor_cand) if tid >= byte_offset]
                    if anchor_ids and (cur_pos + 1 + len(anchor_ids) + 12) <= self.cfg.max_seq_len:
                        # Step ASSISTANT_ID and anchor_ids[:-1] one token at a time to preserve strict causal KV-cache!
                        step_seq = [ASSISTANT_ID, *anchor_ids[:-1]]
                        for aid_step in step_seq:
                            step_t = torch.tensor([[aid_step]], dtype=torch.long, device=self.device)
                            if self.use_cuda:
                                with torch.amp.autocast("cuda", dtype=self.amp_dtype):
                                    _, _, past_kvs = self.model(
                                        step_t,
                                        start_pos=cur_pos,
                                        past_kvs=past_kvs,
                                        use_cache=True,
                                    )
                            else:
                                _, _, past_kvs = self.model(
                                    step_t,
                                    start_pos=cur_pos,
                                    past_kvs=past_kvs,
                                    use_cache=True,
                                )
                            cur_pos += 1
                        if first_vis_t is None:
                            first_vis_t = now_t
                        vis_parts.append(continuation_anchor_cand)
                        vis_raw_bytes.extend(continuation_anchor_cand.encode("utf-8"))
                        ans_content_ids.extend(anchor_ids)
                        anchor_content_len = len(ans_content_ids)
                        filt._emitted_any = True
                        anchor_applied = True
                        cur_input = torch.tensor([[anchor_ids[-1]]], dtype=torch.long, device=self.device)
                        continue

                if saw_assistant and (not was_in_think) and (not filt.in_think) and next_id >= byte_offset:
                    ans_content_ids.append(next_id)
                    vis_raw_bytes.extend(self.tokenizer.token_to_bytes(next_id))
                    # Lexical OOV-Mutant Shield on every finished word boundary (including `is_numbered_list_req`!)
                    if (
                        lexical_oov_shield_active
                        and (not in_code_block)
                        and filt.predicted_intent != "coding.python_basics"
                        and vis_parts
                    ):
                        cur_vis_check = "".join(vis_parts)
                        mut_hit = _find_first_oov_mutant_span_rt(
                            cur_vis_check,
                            check_trailing_word=False,
                            known_words=self._known_ru_words,
                            prompt_words=prompt_known_words,
                        )
                        if mut_hit is not None:
                            draft_before_mut = cur_vis_check[: mut_hit[0]].strip()
                            safe_completed_mut = (
                                ""
                                if is_numbered_list_req
                                else _extract_valid_completed_sentences_rt(
                                    draft_before_mut,
                                    self._known_ru_words,
                                    prompt_known_words,
                                )
                            )
                            if safe_completed_mut:
                                truncated_by_shield = True
                                vis_parts = [safe_completed_mut]
                            else:
                                shield_triggered = True
                            break

                    if shield_gate_active and (not in_code_block) and raw_probs is not None and (next_id in self.tokenizer._content_token_ids):
                        raw_tok_p = float(raw_probs[next_id].item())
                        eff_tok_p = max(raw_tok_p, 0.45) if (next_id in prompt_user_token_ids) else raw_tok_p
                        content_step_metrics.append((eff_tok_p, step_entropy, vis_idx_before))
                        relaxed_prose_shield = bool(
                            lexical_oov_shield_active
                            and filt.predicted_intent
                            in ("language.text_continuation", "knowledge.world_commonsense", "instruction.format_logic")
                        )
                        if relaxed_prose_shield:
                            streak3_bad = (
                                len(content_step_metrics) >= 3
                                and all(p < 0.06 and h > 5.0 for p, h, _ in content_step_metrics[-3:])
                            )
                        else:
                            streak3_bad = (
                                len(content_step_metrics) >= 3
                                and all(p < 0.12 and h > 4.2 for p, h, _ in content_step_metrics[-3:])
                            )
                        win6_bad = False
                        if len(content_step_metrics) >= 6:
                            w6 = content_step_metrics[-6:]
                            mean_p6 = sum(x[0] for x in w6) / 6.0
                            mean_h6 = sum(x[1] for x in w6) / 6.0
                            if relaxed_prose_shield:
                                win6_bad = (mean_p6 < 0.10) or (mean_p6 < 0.14 and mean_h6 > 4.50)
                            else:
                                win6_bad = (mean_p6 < 0.21) or (mean_p6 < 0.27 and mean_h6 > 3.70)
                        if win6_bad or streak3_bad:
                            bad_vis_idx = content_step_metrics[-6][2] if win6_bad else content_step_metrics[-3][2]
                            draft_before = "".join(vis_parts[:bad_vis_idx]).strip()
                            safe_completed = (
                                ""
                                if is_numbered_list_req
                                else _extract_valid_completed_sentences_rt(
                                    draft_before,
                                    self._known_ru_words if lexical_oov_shield_active else None,
                                    prompt_known_words,
                                )
                            )
                            if safe_completed:
                                truncated_by_shield = True
                                vis_parts = [safe_completed]
                            else:
                                shield_triggered = True
                            break

                # Stream out any completed `>= 6`-word sentence safely behind the 6-token sliding shield window
                if (not defer_deltas) and on_delta is not None and vis_parts:
                    if (not shield_gate_active) and (not lexical_oov_shield_active):
                        cur_full = "".join(vis_parts)
                        if len(cur_full) > emitted_stream_len:
                            on_delta(cur_full[emitted_stream_len:])
                            emitted_stream_len = len(cur_full)
                    elif len(content_step_metrics) >= 7:
                        safe_vis_cut = content_step_metrics[-6][2]
                        safe_ready = _extract_valid_completed_sentences_rt(
                            "".join(vis_parts[:safe_vis_cut]),
                            self._known_ru_words if lexical_oov_shield_active else None,
                            prompt_known_words,
                        )
                        if len(safe_ready) > emitted_stream_len:
                            on_delta(safe_ready[emitted_stream_len:])
                            emitted_stream_len = len(safe_ready)

                cur_input = torch.tensor([[next_id]], dtype=torch.long, device=self.device)
        finally:
            if was_training:
                self.model.train()

        # Final word-boundary Lexical OOV-Mutant check at EOS (catches trailing OOV word even without trailing space/punct!)
        if (
            (not cancelled)
            and lexical_oov_shield_active
            and (not shield_triggered)
            and filt.predicted_intent != "coding.python_basics"
        ):
            eos_draft = ("".join(vis_parts) + ("" if truncated_by_shield else filt.flush())).strip()
            truncated_by_shield = True  # `filt.flush()` already consumed into `eos_draft`
            vis_parts = [eos_draft] if eos_draft else []
            if eos_draft:
                mut_eos = _find_first_oov_mutant_span_rt(
                    eos_draft,
                    check_trailing_word=True,
                    known_words=self._known_ru_words,
                    prompt_words=prompt_known_words,
                )
                if mut_eos is not None:
                    draft_before_eos = eos_draft[: mut_eos[0]].strip()
                    safe_eos = (
                        ""
                        if is_numbered_list_req
                        else _extract_valid_completed_sentences_rt(
                            draft_before_eos,
                            self._known_ru_words,
                            prompt_known_words,
                        )
                    )
                    if safe_eos:
                        vis_parts = [safe_eos]
                    else:
                        shield_triggered = True

        # Check Confidence Shield if EOS arrived early (`1..5` content tokens or `< 2`-char fragment) with collapsed probability
        if (
            (not cancelled)
            and shield_gate_active
            and (not shield_triggered)
            and (not truncated_by_shield)
        ):
            if 1 <= len(content_step_metrics) < 6:
                mean_p_short = sum(x[0] for x in content_step_metrics) / float(len(content_step_metrics))
                mean_h_short = sum(x[1] for x in content_step_metrics) / float(len(content_step_metrics))
                relaxed_short = bool(
                    lexical_oov_shield_active
                    and filt.predicted_intent
                    in ("language.text_continuation", "knowledge.world_commonsense", "instruction.format_logic")
                )
                if relaxed_short:
                    if mean_p_short < 0.09 or (mean_p_short < 0.13 and mean_h_short > 4.50):
                        shield_triggered = True
                elif mean_p_short < 0.15 or (mean_p_short < 0.20 and mean_h_short > 4.0):
                    shield_triggered = True
            vis_draft_short = "".join(vis_parts).strip()
            if len(vis_draft_short) < 2 and not vis_draft_short.isdigit():
                shield_triggered = True

        if shield_triggered:
            vis_parts.clear()
            pred_intent = "dialogue.honest_unknown_growing"
            final_text = _honest_shield_reply_text(clean_prompt, is_male=is_male_req)
            if first_vis_t is None:
                first_vis_t = time.perf_counter()
            if on_delta is not None:
                on_delta(final_text)
                emitted_stream_len = len(final_text)
        else:
            if (not cancelled) and (not truncated_by_shield):
                tail = filt.flush()
                if tail:
                    if first_vis_t is None:
                        first_vis_t = time.perf_counter()
                    vis_parts.append(tail)
            final_text = "".join(vis_parts).strip()
            pred_intent = filt.predicted_intent
            if (not cancelled) and (not defer_deltas) and on_delta is not None and len(final_text) > emitted_stream_len:
                on_delta(final_text[emitted_stream_len:])
                emitted_stream_len = len(final_text)

        def _symbolic_draft_corrupt(txt: str) -> bool:
            if not txt or len(txt) < 4 or "`" in txt or txt.count("(") != txt.count(")"):
                return True
            if self._known_ru_words and _find_first_oov_mutant_span_rt(
                txt,
                check_trailing_word=True,
                known_words=self._known_ru_words,
                prompt_words=prompt_known_words,
            ) is not None:
                return True
            return False

        # Neuro-Symbolic AST `<|calc|>` Exactness Verification & Completion (arithmetic, story math, mass comparison!)
        if (not cancelled) and (not shield_triggered) and calc_used and calc_res is not None:
            pred_intent = "reasoning.basic_math_logic"
            if (not calc_res.ok) or _symbolic_draft_corrupt(final_text):
                final_text = calc_res.russian_summary
            elif calc_res.kind == "mass_equal":
                low_ft = final_text.lower().replace("ё", "е")
                m1_l = calc_res.mat1.lower().replace("ё", "е")
                m2_l = calc_res.mat2.lower().replace("ё", "е")
                has_eq = any(k in low_ft for k in ("одинаков", "равн", "поровну"))
                has_both_mats = (not m1_l or m1_l in low_ft) and (not m2_l or m2_l in low_ft)
                if (not has_eq) or (not has_both_mats):
                    final_text = calc_res.russian_summary
            elif calc_res.kind == "mass_diff":
                low_ft = final_text.lower().replace("ё", "е")
                win_mat_l = calc_res.mat1.lower().replace("ё", "е")
                lose_mat_l = calc_res.mat2.lower().replace("ё", "е")
                text_nums = _re.findall(r"(?<![A-Za-zА-Яа-яЁё_])-?\d+(?:\.\d+)?", final_text)
                claims_equal = any(k in low_ft for k in ("одинаков", "равн", "поровну"))
                has_both_mats = (not win_mat_l or win_mat_l in low_ft) and (not lose_mat_l or lose_mat_l in low_ft)
                if claims_equal or (not has_both_mats) or (calc_res.result_str not in text_nums):
                    final_text = calc_res.russian_summary
            elif calc_res.kind in ("process_parallel", "process_sequential", "process_capacity_batches"):
                low_ft = _replace_ru_num_spans(final_text).lower().replace("ё", "е")
                low_pq = clean_prompt.lower().replace("ё", "е")
                text_nums = _re.findall(r"(?<![A-Za-zА-Яа-яЁё_])-?\d+(?:\.\d+)?", low_ft)
                has_ans_num = calc_res.result_str in text_nums
                has_ans_unit = bool(
                    _re.search(rf"\b{_re.escape(calc_res.result_str)}\s+(?:минут\w*|секунд\w*|час\w*)\b", low_ft)
                )
                has_alien_proc_obj = any(
                    st in low_ft and st not in low_pq
                    for st in (
                        "котлет", "рубаш", "полотен", "простын", "шарф", "картофел", "кукуруз",
                        "свекл", "пельмен", "морков", "булоч", "печен", "пирож", "формоч",
                        "блин", "ломтик", "сырник", "кекс", "вафл", "аккумулятор", "пассажир",
                        "хор", "песн", "мелоди", "оркестр", "музыкант", "бель", "стирал",
                        "сушилк", "посудомоеч", "кофевар", "чайник", "тостер",
                        "сковород", "духовк", "кастрюл", "турк", "ковш", "паровар", "лодк", "печк", "машин",
                    )
                )
                bad_proc_eq = False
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
                        bad_proc_eq = True
                        break
                naive_mult = calc_res.sub_results[0] if calc_res.sub_results else ""
                claims_naive_trap = (
                    calc_res.kind == "process_parallel"
                    and bool(naive_mult)
                    and naive_mult != calc_res.result_str
                    and (naive_mult in text_nums)
                    and not bool(_re.search(rf"\bне\s+{_re.escape(naive_mult)}\b", low_ft))
                )
                expected_proc_verb = _process_verb_plural_rt(low_pq)
                wrong_proc_verb = (
                    calc_res.kind == "process_capacity_batches"
                    and expected_proc_verb != "обрабатываются"
                    and any(
                        v_other in low_ft
                        for v_other in ("варятся", "жарятся", "пекутся", "сохнут", "заряжаются", "стираются")
                        if v_other != expected_proc_verb
                    )
                )
                missing_batches = (
                    calc_res.kind == "process_capacity_batches"
                    and bool(calc_res.sub_results)
                    and (
                        (calc_res.sub_results[0] not in text_nums)
                        or (len(calc_res.sub_results) >= 2 and calc_res.sub_results[1] not in text_nums)
                        or (len(calc_res.sub_results) >= 3 and calc_res.sub_results[2] not in text_nums)
                        or (len(calc_res.sub_results) >= 2 and calc_res.sub_results[1] != "1" and "по 1 за раз" in low_ft)
                        or (
                            len(calc_res.sub_results) >= 2
                            and calc_res.sub_results[1] == "1"
                            and f"в {calc_res.sub_results[0]} " not in low_ft
                        )
                        or wrong_proc_verb
                    )
                )
                missing_cap_parallel = (
                    calc_res.kind == "process_parallel"
                    and len(calc_res.sub_results) >= 3
                    and ((calc_res.sub_results[1] not in text_nums) or (calc_res.sub_results[2] not in text_nums))
                )
                if (
                    (not has_ans_num)
                    or (not has_ans_unit)
                    or has_alien_proc_obj
                    or bad_proc_eq
                    or claims_naive_trap
                    or missing_batches
                    or missing_cap_parallel
                    or len(final_text) < 4
                ):
                    final_text = calc_res.russian_summary
            elif calc_res.kind == "story_math":
                norm_p = _replace_ru_num_spans(_re.sub(r"(?<=\d),(?=\d)", ".", clean_prompt))
                prompt_nums = _re.findall(r"(?<![A-Za-zА-Яа-яЁё_])-?\d+(?:\.\d+)?", norm_p)
                expr_nums = _re.findall(r"-?\d+(?:\.\d+)?", calc_res.expr_str)
                text_nums = _re.findall(r"(?<![A-Za-zА-Яа-яЁё_])-?\d+(?:\.\d+)?", final_text)
                allowed_nums = set(prompt_nums) | set(expr_nums) | set(calc_res.sub_results) | {calc_res.result_str}
                has_alien = any(n not in allowed_nums for n in text_nums)
                has_final = calc_res.result_str in text_nums
                bad_eq = False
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
                    if (not ev_lhs.ok) or ev_lhs.result_str != m_eq.group(2):
                        bad_eq = True
                        break
                stated_finals = _re.findall(
                    r"(?:итого(?:\s+стало|\s+осталось)?|стало|осталось|всего|ответ:?)\s*:?\s*(-?\d+(?:\.\d+)?)",
                    final_text.lower(),
                )
                wrong_final = bool((not stated_finals and "=" not in final_text) or (stated_finals and stated_finals[-1] != calc_res.result_str))
                bad_ru_plural = bool(
                    _re.search(r"\b[1234]\s+(?:яблок|книг|груш|слив|машин|птиц|конфет|тетрадей|карандашей)\b", final_text.lower())
                )
                if has_alien or (not has_final) or bad_eq or wrong_final or bad_ru_plural or len(final_text) < 4:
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

        # Weekday modular shift exactness verification (`self.step > 0`)
        if (not cancelled) and (not shield_triggered) and wd_res is not None:
            ans_stem = str(wd_res["answer_stem"])
            tgt_off = int(wd_res.get("target_offset", 0))
            low_ft = final_text.lower().replace("ё", "е")
            last_clause = low_ft.split(",")[-1] if "," in low_ft else low_ft
            wrong_tail_day = any(
                st != ans_stem and st in last_clause
                for st in _WEEKDAYS_STEM_RT
            )
            wrong_target_anchor = (
                (tgt_off == -2 and ("позавчера" not in last_clause or "вчера" in last_clause.replace("позавчера", "")))
                or (tgt_off == -1 and "позавчера" in last_clause)
                or (tgt_off == 2 and ("послезавтра" not in last_clause or "завтра" in last_clause.replace("послезавтра", "")))
                or (tgt_off == 1 and "послезавтра" in last_clause)
            )
            if _symbolic_draft_corrupt(final_text) or (ans_stem not in low_ft) or wrong_tail_day or wrong_target_anchor or len(final_text) < 4:
                final_text = str(wd_res["russian_summary"])

        # Transitive chain exactness verification (`self.step > 0`)
        if (not cancelled) and (not shield_triggered) and tr_res is not None:
            e_max = str(tr_res["max_entity"])
            e_min = str(tr_res["min_entity"])
            need_min = bool(tr_res["ask_min"])
            need_max = bool(tr_res["ask_max"])
            ok_tr = not _symbolic_draft_corrupt(final_text)
            if need_min and e_min.lower().replace("ё", "е") not in final_text.lower().replace("ё", "е"):
                ok_tr = False
            if need_max and e_max.lower().replace("ё", "е") not in final_text.lower().replace("ё", "е"):
                ok_tr = False
            if (not need_max) and need_min and e_max.lower() in final_text.split("(")[0].lower():
                ok_tr = False
            if (not need_min) and need_max and e_min.lower() in final_text.split("(")[0].lower():
                ok_tr = False
            if not ok_tr or len(final_text) < 4:
                final_text = str(tr_res["russian_summary"])

        # Strict Comma-List & Hard Word-Limit Post-Verification (`self.step > 0`)
        if (not cancelled) and (not shield_triggered) and self.step > 0 and final_text:
            final_text = _postcheck_strict_format_ru(clean_prompt, final_text)

        # Neuro-Symbolic Numeric Slot Verification for A2 Timer & Volume Hints (`12 минут`, `25 процентов`, ...)
        if (not cancelled) and (not shield_triggered) and self.step > 0 and pred_intent in ("action_hint.timer_reminder", "action_hint.media_volume"):
            final_text = _sync_action_hint_numeric_slots(clean_prompt, pred_intent, final_text)

        # Dual-gender morphological consistency guarantee when masculine voice requested (skipping narrators & historical roles!)
        if (
            (not cancelled)
            and (not shield_triggered)
            and is_male_req
            and final_text
            and pred_intent not in ("language.text_continuation", "instruction.format_logic")
        ):
            final_text = _adapt_fem_to_masc_ru(final_text)

        # Enforce Russian past-tense gender agreement on weekdays (`была среда / пятница / суббота`, `было воскресенье`, `0` `был среда`)
        if (not cancelled) and final_text:
            final_text = _fix_weekday_past_gender_ru(final_text)

        # Clean up any orphan closing `»`, trailing unmatched `«`, or unmatched `(` / `)` outside code spans
        if (not cancelled) and final_text:
            final_text = _fix_orphan_guillemets(final_text)
            final_text = _fix_orphan_parens(final_text)

        # Final Zero-Empty-Response guarantee: NEVER return `text=""` when `not cancelled`!
        if (not cancelled) and (not final_text.strip()):
            if self.step > 0:
                shield_triggered = True
                pred_intent = "dialogue.honest_unknown_growing"
                final_text = _honest_shield_reply_text(clean_prompt, is_male=is_male_req)
            else:
                final_text = "…"
            if first_vis_t is None:
                first_vis_t = time.perf_counter()
            if on_delta is not None:
                on_delta(final_text)
        elif (not cancelled) and (not shield_triggered) and defer_deltas and on_delta is not None and final_text:
            on_delta(final_text)

        elapsed_s = max(1e-4, time.perf_counter() - t0)
        ttft_ms = round(((first_vis_t or first_any_t or time.perf_counter()) - t0) * 1000.0, 1)
        gen_s = max(1e-4, time.perf_counter() - (first_any_t or t0))
        n_tok = len(generated_ids)
        tok_s = round(float(n_tok) / gen_s, 1) if n_tok >= 2 else round(float(n_tok) / elapsed_s, 1)
        return {
            "cancelled": cancelled,
            "text": final_text,
            "thinking": filt.thinking_text,
            "predicted_intent": pred_intent,
            "calc_used": symbolic_used,
            "shield_triggered": shield_triggered,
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
                allow_shield=False,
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
            if self.step == 0 or not ms_file.exists():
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
        ver_tag = _seed_version_tag_rt(self.cfg.vocab_size, self.cfg.d_model)
        disp_name = f"Skynet-Seed {ver_tag}"
        b_label = f"{disp_name} · Своя сеть"
        stage_num = 3 if ver_tag == "v0.3" else (2 if (self.cfg.vocab_size >= 12288 or self.cfg.d_model >= 512) else (1 if self.cfg.vocab_size >= 8192 else 0))
        self.model_label = disp_name
        self.badge_label = b_label
        manifest_doc = {
            "schema": "skynet-seed-manifest-v1",
            "id": "skynet-seed-v0.1",
            "display_name": disp_name,
            "badge_label": b_label,
            "format": "pytorch",
            "license": "SkynetVS-Own",
            "architecture": "SkynetSeedTransformerV1 · RoPE-GQA-SwiGLU",
            "stage": stage_num,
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
        self._known_ru_words = _load_known_ru_words_rt(self.seed_dir)
        self.cfg = _make_seed_config_for_vocab(self.tokenizer.vocab_size)
        model = SkynetSeedTransformerV1(self.cfg)
        model.init_from_scratch(seed=int(random_seed))
        model = model.to(device=self.device, dtype=torch.float32)
        self.model = model
        self.optimizer = self._build_optimizer(lr=6e-4)
        self.step = 0
        self.tokens_seen = 0
        self.trained_dual_gender = True
        self.auto_stopped_overfit_guard = False
        self._best_val_state_cpu = None
        self.auto_healed_step0 = False
        self.val_stall_streak = 0

        with torch.no_grad():
            off = self.tokenizer.byte_token_offset
            probe_x = torch.arange(off, off + 24, dtype=torch.long, device=self.device).unsqueeze(0)
            self.model.train()
            tr_o1, _, _ = self.model(probe_x)
            tr_o2, _, _ = self.model(probe_x)
            dropout_train_diff = float((tr_o1 - tr_o2).abs().max().item())
            self.model.eval()
            ev_o1, _, _ = self.model(probe_x)
            ev_o2, _, _ = self.model(probe_x)
            dropout_eval_diff = float((ev_o1 - ev_o2).abs().max().item())

        lessons, probes, fp, train_pairs, val_pairs, pretrain_pairs = self._get_cached_dataset_bundle()
        self.curriculum_fingerprint = fp
        self.loss_initial = self.evaluate_loss(train_pairs, max_items=80)
        self.val_loss_initial = self.evaluate_loss(val_pairs, max_items=80)
        self.loss_current = self.loss_initial
        self.val_loss_current = self.val_loss_initial
        self.best_val_loss = self.val_loss_initial

        # Armor 1: completely purge old milestones (e.g. 0.9.44 step_000000.pt with vocab_size=4096) before saving!
        shutil.rmtree(self.seed_dir / "milestones", ignore_errors=True)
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
            "pretrain_pairs_count": len(pretrain_pairs),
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
        lessons, probes, cur_fp, train_pairs, val_pairs, pretrain_pairs = self._get_cached_dataset_bundle()
        if cur_fp != self.curriculum_fingerprint:
            self.curriculum_fingerprint = cur_fp
            self.val_stall_streak = 0
            self.auto_stopped_overfit_guard = False
            self._best_val_state_cpu = None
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
        is_v03 = bool(self.cfg.vocab_size >= 16384 or self.cfg.d_model >= 576)
        is_large_v02 = bool(self.cfg.vocab_size >= 12288 and len(train_pairs) >= 4000)
        has_pretrain = bool(pretrain_pairs)
        scaled_lr = float(lr) * (1.22 if (is_v03 and grad_accum == 2) else (1.38 if grad_accum == 2 else 1.0))
        lr_horizon = 1360.0 if is_v03 else (960.0 if is_large_v02 else 520.0)
        min_autostop_step = (1600 if has_pretrain else 1120) if is_v03 else (1040 if is_large_v02 else 720)
        start_step = self.step
        if start_step > 0:
            eff_base_lr = max(2.0e-4 if (is_v03 or is_large_v02) else 1.8e-4, scaled_lr / (1.0 + float(start_step) / lr_horizon))
            warmup_steps = 6
        else:
            eff_base_lr = scaled_lr
            warmup_steps = 16 if is_v03 else 12
        min_lr = eff_base_lr * 0.32
        default_ms = [320, 640, 1280, 1600] if is_v03 else ([160, 480, 960, 1280] if is_large_v02 else [100, 320, 640, 960])
        milestone_set = set(diary_milestones or default_ms)

        rng = random.Random(20261230 + self.step * 17)
        deck = list(train_pairs)
        rng.shuffle(deck)
        cursor = 0
        pt_deck = list(pretrain_pairs) if has_pretrain else []
        if pt_deck:
            rng.shuffle(pt_deck)
        pt_cursor = 0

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
            # Two-phase curriculum ratio:
            # Phase 1 (`steps 0..399`): 70% Russian Pre-training (full Causal LM) + 30% Cognitive SFT
            # Phase 2 (`steps >= 400`): 85% Cognitive SFT + 15% Pre-training replay (preserves Russian fluency!)
            if pt_deck:
                pt_ratio = 0.70 if self.step < 400 else 0.15
                n_pt_in_batch = max(1, min(bsz - 1, int(round(float(bsz) * pt_ratio))))
            else:
                n_pt_in_batch = 0
            n_sft_in_batch = bsz - n_pt_in_batch

            for _acc_i in range(grad_accum):
                if self._pause_event.is_set():
                    paused = True
                    break
                batch_items: list[tuple[list[int], list[int]]] = []
                for _ in range(n_pt_in_batch):
                    if pt_cursor >= len(pt_deck):
                        rng.shuffle(pt_deck)
                        pt_cursor = 0
                    batch_items.append(pt_deck[pt_cursor])
                    pt_cursor += 1
                for _ in range(n_sft_in_batch):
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
                    if self.step >= 800:
                        try:
                            # Keep exact original tensor dtype (float32 for RMSNorm/RoPE!) to avoid fp16 rounding drift
                            self._best_val_state_cpu = {
                                k: v.detach().to("cpu").clone()
                                for k, v in self.model.state_dict().items()
                            }
                        except Exception:
                            self._best_val_state_cpu = None
                else:
                    self.val_stall_streak += 1

                tr_stop_2 = 0.058 if is_v03 else 0.065
                tr_stop_1 = 0.028 if is_v03 else 0.028
                if self.step >= min_autostop_step and (
                    (train_eval <= tr_stop_2 and self.val_stall_streak >= 2)
                    or (train_eval <= tr_stop_1 and self.val_stall_streak >= 1)
                ):
                    auto_stopped = True
                    self.auto_stopped_overfit_guard = True
                    if self._best_val_state_cpu is not None and val_eval > self.best_val_loss + 0.025:
                        try:
                            restored_sd = {
                                k: v.to(device=self.device)
                                for k, v in self._best_val_state_cpu.items()
                            }
                            self.model.load_state_dict(restored_sd, strict=True)
                            self.val_loss_current = self.best_val_loss
                        except Exception:
                            pass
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
                    tr_stop_2e = 0.058 if is_v03 else 0.065
                    tr_stop_1e = 0.028 if is_v03 else 0.028
                    if self.step >= min_autostop_step and (
                        (self.loss_current <= tr_stop_2e and self.val_stall_streak >= 2)
                        or (self.loss_current <= tr_stop_1e and self.val_stall_streak >= 1)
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
        self._best_val_state_cpu = None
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
            "auto_healed_step0": engine.auto_healed_step0,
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
                max_tokens = min(220, max(24, int(req.get("max_tokens") or 160)))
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
                    on_think=lambda th: _emit(out_lock, {"event": "think_delta", "id": req_id, "text": th}),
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
                        "shield_triggered": bool(res.get("shield_triggered", False)),
                        "thinking": str(res.get("thinking") or ""),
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
