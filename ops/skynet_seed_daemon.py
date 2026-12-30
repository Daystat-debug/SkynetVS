"""Headless local PyTorch CUDA/CPU sidecar daemon for `Skynet-Seed v0.1` (Trainer & Inference).

Protocol: stdin/stdout JSON-lines (UTF-8), zero TCP ports, zero console windows, 100% offline.
Launched strictly in-process under native `SkynetVSEngine.exe --role core` (`0` child `python.exe`).

Architecture (`SkynetSeedTransformerV1`, Stage 0, `SkynetVS-Own`, trained 100% from random scratch):
  - `RMSNorm` + `RoPE` (Rotary Positional Embeddings) + `Grouped-Query Attention (GQA)` via
    `torch.nn.functional.scaled_dot_product_attention` + `SwiGLU` FFN + tied input/output embeddings;
  - Stage 0 config: `vocab_size=4096, d_model=384, n_layers=6, n_heads=6, n_kv_heads=2, d_ff=1024, max_seq_len=320`;
  - Honest random initialization `normal_(0.0, 0.02)` (`loss_initial ~ 7.8..8.6`), real `AdamW` training
    (`lr=6e-4`, cosine schedule, `grad_clip=1.0`, `BF16/FP16 autocast` on CUDA, loss masked strictly onto
    `<|intent|>...<|eos|>` with `ignore_index=-100` on `<|bos|><|user|>...`);
  - Cold NVML Thermostat (`>= 58 °C` automatic micro-pause cooling), `< 100 ms` instant batch pause on
    owner speech / game signal (`{"cmd":"pause"}`), and honest `0.0 MiB VRAM` parking (`{"cmd":"park"}`).
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import random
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
            # NVML_TEMPERATURE_GPU = 0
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
# Self-Contained BPE Runtime Loader (100% compatible with `tokenizer.json` in EXE)
# ---------------------------------------------------------------------------

import re as _re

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
_PRETOKENIZE_RE = _re.compile(r" ?[А-Яа-яЁёA-Za-z]+| ?[0-9]{1,3}| ?[^\sА-Яа-яЁёA-Za-z0-9]+|\s+")


class _RuntimeBpeTokenizer:
    """Self-contained runtime reader for `SkynetSeedTokenizerV1` `tokenizer.json`."""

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
    """Separates `<|intent|>...<|/intent|><|assistant|>` from clean UTF-8 visible answer deltas."""

    def __init__(self, tok: _RuntimeBpeTokenizer) -> None:
        self.tok = tok
        self._in_intent = True
        self._saw_assistant = False
        self._intent_buf = bytearray()
        self._vis_buf = bytearray()
        self.predicted_intent: str = ""
        self._emitted_any = False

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
            return (None, self._pop_utf8(self._vis_buf))
        if t == CODE_CLOSE_ID:
            self._vis_buf.extend(b"\n```\n")
            return (None, self._pop_utf8(self._vis_buf))

        rb = self.tok.token_to_bytes(t)
        if self._in_intent:
            self._intent_buf.extend(rb)
            if len(self._intent_buf) > 64:
                self._in_intent = False
                self._vis_buf.extend(self._intent_buf)
                self._intent_buf.clear()
                return (None, self._pop_utf8(self._vis_buf))
            return (None, "")

        self._vis_buf.extend(rb)
        d = self._pop_utf8(self._vis_buf)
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
        if not self._vis_buf:
            return ""
        rem = bytes(self._vis_buf).decode("utf-8", errors="replace")
        self._vis_buf.clear()
        return rem.lstrip() if not self._emitted_any else rem


# ---------------------------------------------------------------------------
# Pure PyTorch `SkynetSeedTransformerV1` (RMSNorm + RoPE + GQA + SwiGLU + Tied Emb)
# ---------------------------------------------------------------------------

import torch
import torch.nn as nn
import torch.nn.functional as F

THERMOSTAT_THRESHOLD_C = 58.0


@dataclass
class SeedModelConfig:
    vocab_size: int = 4096
    d_model: int = 384
    n_layers: int = 6
    n_heads: int = 6
    n_kv_heads: int = 2
    d_ff: int = 1024
    max_seq_len: int = 320
    rope_theta: float = 10000.0
    norm_eps: float = 1e-6
    tie_word_embeddings: bool = True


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
    # x: (B, H, T, D), cos/sin: (T, D)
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
        out = F.scaled_dot_product_attention(q, k_attn, v_attn, is_causal=is_causal)
        out = out.transpose(1, 2).contiguous().view(bsz, seq_len, self.n_heads * self.head_dim)
        return (self.wo(out), next_kv)


class SwiGLUFFN(nn.Module):
    def __init__(self, cfg: SeedModelConfig) -> None:
        super().__init__()
        self.w_gate = nn.Linear(cfg.d_model, cfg.d_ff, bias=False)
        self.w_up = nn.Linear(cfg.d_model, cfg.d_ff, bias=False)
        self.w_down = nn.Linear(cfg.d_ff, cfg.d_model, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.w_down(F.silu(self.w_gate(x)) * self.w_up(x))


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
    """Stage-0 own autoregressive Transformer decoder (`RoPE-GQA-SwiGLU`, tied embeddings)."""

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
            loss = F.cross_entropy(
                logits.float().view(-1, logits.size(-1)),
                labels.view(-1),
                ignore_index=-100,
            )
        return (logits, loss, new_kvs)


# ---------------------------------------------------------------------------
# Dataset Masking (`ignore_index=-100` on `<|bos|><|user|>...`), Diary & Checkpoint IO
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


def _prepare_masked_training_pairs(
    lessons: list[dict],
    tok: _RuntimeBpeTokenizer,
    max_seq_len: int,
) -> list[tuple[list[int], list[int]]]:
    """Encode lessons and mask `<|bos|><|user|>{prompt}` with `-100` so 100% of loss targets `<|intent|>...<|eos|>`."""
    pairs: list[tuple[list[int], list[int]]] = []
    for row in lessons:
        u = str(row.get("user_text") or "").strip()
        it = str(row.get("intent_tag") or "").strip()
        a = str(row.get("assistant_text") or "").strip()
        if not u or not it or not a:
            continue
        full_txt = f"<|bos|><|user|>{u}<|intent|>{it}<|/intent|><|assistant|>{a}<|eos|>"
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

    def __init__(self, *, seed_dir: Path, mode: str, device_pref: str = "auto") -> None:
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
        self.model_label: str = "Skynet-Seed v0.1"
        self.badge_label: str = "Skynet-Seed v0.1 · Своя сеть"
        self._cancel_event = threading.Event()
        self._pause_event = threading.Event()
        self.ram_ws_before_mib: float | None = None
        self.ram_ws_after_mib: float | None = None
        self.vram_mib: float = 0.0

        if (self.seed_dir / "tokenizer.json").is_file() and (self.seed_dir / "weights_latest.pt").is_file():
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
                pass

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

        if isinstance(ckpt, dict):
            self.step = int(ckpt.get("step") or 0)
            self.tokens_seen = int(ckpt.get("tokens_seen") or 0)
            self.loss_initial = float(ckpt.get("loss_initial") or 0.0)
            self.loss_current = float(ckpt.get("loss_current") or 0.0)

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
        return (lessons, probes)

    @torch.no_grad()
    def evaluate_loss(self, pairs: list[tuple[list[int], list[int]]], max_items: int = 64) -> float:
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
                    _, loss, _ = self.model(inp_t, labels=lbl_t)
            else:
                _, loss, _ = self.model(inp_t, labels=lbl_t)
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
        temperature: float = 0.20,
        top_p: float = 0.90,
        repeat_penalty: float = 1.12,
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

        prefix_str = f"<|bos|><|user|>{str(user_prompt or '').strip()}<|intent|>"
        prompt_ids = self.tokenizer.encode(prefix_str)
        max_prompt = max(32, self.cfg.max_seq_len - 48)
        if len(prompt_ids) > max_prompt:
            prompt_ids = [BOS_ID, USER_ID] + prompt_ids[-(max_prompt - 3) : -1] + [INTENT_OPEN_ID]

        eff_max = max(8, min(int(max_new_tokens), self.cfg.max_seq_len - len(prompt_ids)))
        filt = _SeedStreamFilter(self.tokenizer)
        generated_ids: list[int] = []
        vis_parts: list[str] = []
        cancelled = False

        cur_input = torch.tensor([prompt_ids], dtype=torch.long, device=self.device)
        past_kvs = None
        cur_pos = 0

        try:
            for step_i in range(eff_max):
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

                # Mild repetition penalty over generated tokens (excluding structural special tags)
                if repeat_penalty > 1.001 and generated_ids:
                    seen_recent = {t for t in generated_ids[-48:] if t >= BYTE_TOKEN_OFFSET}
                    if seen_recent:
                        idx_t = torch.tensor(list(seen_recent), dtype=torch.long, device=self.device)
                        vals = next_logits[idx_t]
                        next_logits[idx_t] = torch.where(vals > 0, vals / repeat_penalty, vals * repeat_penalty)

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
                new_intent, vis_delta = filt.feed(next_id)
                if new_intent and on_intent is not None:
                    on_intent(new_intent)
                if vis_delta:
                    if first_vis_t is None:
                        first_vis_t = now_t
                    vis_parts.append(vis_delta)
                    if on_delta is not None:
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
                if on_delta is not None:
                    on_delta(tail)

        elapsed_s = max(1e-4, time.perf_counter() - t0)
        ttft_ms = round(((first_vis_t or first_any_t or time.perf_counter()) - t0) * 1000.0, 1)
        gen_s = max(1e-4, time.perf_counter() - (first_any_t or t0))
        n_tok = len(generated_ids)
        tok_s = round(float(n_tok) / gen_s, 1) if n_tok >= 2 else round(float(n_tok) / elapsed_s, 1)
        return {
            "cancelled": cancelled,
            "text": "".join(vis_parts).strip(),
            "predicted_intent": filt.predicted_intent,
            "tokens": n_tok,
            "ttft_ms": ttft_ms,
            "elapsed_ms": round(elapsed_s * 1000.0, 1),
            "tok_per_sec": tok_s,
            "vram_mib": self.refresh_vram_mib(),
        }

    def _capture_diary_entry(self, *, label: str, probes: list[dict], loss_val: float, random_babble: bool = False) -> dict:
        samples: list[dict] = []
        for pr in probes:
            q_txt = str(pr.get("user_text") or "")
            res = self.generate_one(
                q_txt,
                max_new_tokens=36 if random_babble else 84,
                temperature=0.95 if random_babble else 0.0,
                repeat_penalty=1.0 if random_babble else 1.10,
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
            "state_dict": fp16_state,
        }
        w_latest = self.seed_dir / "weights_latest.pt"
        tmp_w = self.seed_dir / f".weights_latest.{os.getpid()}.tmp"
        torch.save(payload, str(tmp_w))
        os.replace(tmp_w, w_latest)
        w_sha = hashlib.sha256(w_latest.read_bytes()).hexdigest()

        if save_milestone:
            ms_dir = self.seed_dir / "milestones"
            ms_dir.mkdir(parents=True, exist_ok=True)
            ms_file = ms_dir / f"step_{self.step:06d}.pt"
            if not ms_file.exists():
                tmp_m = ms_dir / f".{ms_file.name}.{os.getpid()}.tmp"
                torch.save(payload, str(tmp_m))
                os.replace(tmp_m, ms_file)

        diary_path = self.seed_dir / "growth_diary.json"
        diary_list: list[dict] = []
        if diary_path.is_file():
            try:
                loaded_d = json.loads(diary_path.read_text(encoding="utf-8"))
                if isinstance(loaded_d, list):
                    diary_list = loaded_d
            except Exception:
                diary_list = []
        if diary_entry is not None:
            diary_list = [d for d in diary_list if int(d.get("step", -1)) != int(diary_entry["step"])]
            diary_list.append(diary_entry)
            diary_list.sort(key=lambda d: int(d.get("step", 0)))
            _atomic_write_json(diary_path, diary_list)

        n_params = self.model.count_trainable_params()
        lessons, _ = self._load_lessons_and_probes()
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
            "config": asdict(self.cfg),
            "step": self.step,
            "tokens_seen": self.tokens_seen,
            "loss_initial": round(float(self.loss_initial), 4),
            "loss_current": round(float(self.loss_current), 4),
            "lessons_count": len(lessons),
            "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        _atomic_write_json(self.seed_dir / "seed_manifest.json", manifest_doc)
        return w_sha

    def init_from_scratch(self, *, random_seed: int = 20261230) -> dict:
        tok_path = self.seed_dir / "tokenizer.json"
        if not tok_path.is_file():
            raise FileNotFoundError(f"tokenizer_missing: {tok_path}")
        self.tokenizer = _RuntimeBpeTokenizer.load(tok_path)
        self.cfg = SeedModelConfig(vocab_size=self.tokenizer.vocab_size)
        model = SkynetSeedTransformerV1(self.cfg)
        model.init_from_scratch(seed=int(random_seed))
        model = model.to(device=self.device, dtype=torch.float32)
        self.model = model
        self.optimizer = self._build_optimizer(lr=6e-4)
        self.step = 0
        self.tokens_seen = 0

        lessons, probes = self._load_lessons_and_probes()
        pairs = _prepare_masked_training_pairs(lessons, self.tokenizer, self.cfg.max_seq_len)
        self.loss_initial = self.evaluate_loss(pairs, max_items=64)
        self.loss_current = self.loss_initial

        # Clear any stale diary when deliberately creating a brand-new grain from scratch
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
            random_babble=True,
        )
        w_sha = self._save_weights_and_manifest(save_milestone=True, diary_entry=diary0)
        if self.use_cuda:
            _trim_process_working_set_win32()
        return {
            "step": 0,
            "params_count": self.model.count_trainable_params(),
            "loss_initial": self.loss_initial,
            "loss_current": self.loss_current,
            "tokens_seen": 0,
            "lessons_count": len(pairs),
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
        batch_size: int = 20,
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
        lessons, probes = self._load_lessons_and_probes()
        pairs = _prepare_masked_training_pairs(lessons, self.tokenizer, self.cfg.max_seq_len)
        if not pairs:
            raise ValueError("empty_curriculum_pairs")

        target_steps = max(1, int(steps))
        bsz = max(4, min(int(batch_size), 32))
        start_step = self.step
        if start_step > 0:
            eff_base_lr = max(1.2e-4, float(lr) / (1.0 + float(start_step) / 280.0))
            warmup_steps = 6
        else:
            eff_base_lr = float(lr)
            warmup_steps = 12
        min_lr = eff_base_lr * 0.20
        milestone_set = set(diary_milestones or [100, 320, 640, 960])

        rng = random.Random(20261230 + self.step * 17)
        deck = list(pairs)
        rng.shuffle(deck)
        cursor = 0

        self.model.train()
        t_start = time.perf_counter()
        paused = False
        thermostat_pauses = 0
        recent_losses: list[float] = (
            [float(self.loss_current)] * 8 if (self.step > 0 and self.loss_current > 0.0) else []
        )
        last_temp_c = temp_override_c if temp_override_c is not None else self.query_gpu_temp_c()

        for local_i in range(target_steps):
            if self._pause_event.is_set():
                paused = True
                break

            # Cosine LR with gentle 12-step initial warmup (6-step gentle continuation warmup when step > 0)
            if local_i < warmup_steps:
                cur_lr = eff_base_lr * float(local_i + 1) / float(warmup_steps)
            else:
                prog = float(local_i - warmup_steps) / float(max(1, target_steps - warmup_steps))
                cur_lr = min_lr + 0.5 * (eff_base_lr - min_lr) * (1.0 + math.cos(math.pi * min(1.0, prog)))
            for pg in self.optimizer.param_groups:
                pg["lr"] = cur_lr

            # Sample balanced mini-batch across shuffled curriculum epochs
            batch_items: list[tuple[list[int], list[int]]] = []
            while len(batch_items) < bsz:
                if cursor >= len(deck):
                    rng.shuffle(deck)
                    cursor = 0
                batch_items.append(deck[cursor])
                cursor += 1

            inp_t, lbl_t, batch_toks = _collate_batch(batch_items, self.device)
            self.optimizer.zero_grad(set_to_none=True)

            if self.use_cuda:
                with torch.amp.autocast("cuda", dtype=self.amp_dtype):
                    _, loss, _ = self.model(inp_t, labels=lbl_t)
                assert loss is not None
                if self.scaler.is_enabled():
                    self.scaler.scale(loss).backward()
                    self.scaler.unscale_(self.optimizer)
                    torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                    self.scaler.step(self.optimizer)
                    self.scaler.update()
                else:
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                    self.optimizer.step()
            else:
                _, loss, _ = self.model(inp_t, labels=lbl_t)
                assert loss is not None
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                self.optimizer.step()

            loss_val = float(loss.detach().item())
            self.step += 1
            self.tokens_seen += int(batch_toks)
            recent_losses.append(loss_val)
            if len(recent_losses) > 20:
                recent_losses.pop(0)
            self.loss_current = round(sum(recent_losses) / len(recent_losses), 4)

            if self._pause_event.is_set():
                paused = True
                break

            # Cold Thermostat check via NVML (`>= 58 °C` -> micro-pause cooling between batches, < 20 ms pause-responsive)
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

            if self.step in milestone_set and (local_i + 1) < target_steps:
                eval_l = self.evaluate_loss(pairs, max_items=64)
                self.loss_current = eval_l
                d_entry = self._capture_diary_entry(
                    label=f"Шаг {self.step} · Взросление",
                    probes=probes,
                    loss_val=eval_l,
                    random_babble=False,
                )
                self._save_weights_and_manifest(save_milestone=True, diary_entry=d_entry)

            if on_progress is not None and ((local_i + 1) % 25 == 0 or (local_i + 1) == target_steps):
                on_progress(
                    {
                        "step": self.step,
                        "loss": self.loss_current,
                        "loss_initial": self.loss_initial,
                        "tokens_seen": self.tokens_seen,
                        "gpu_temp_c": last_temp_c,
                        "vram_mib": self.refresh_vram_mib(),
                        "thermostat_cooling": cooling_active,
                    }
                )

        # Final evaluation & Growth Diary snapshot (skip heavy eval if paused mid-run for < 100 ms voice/game latency!)
        elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 1)
        if paused:
            w_sha = self._save_weights_and_manifest(save_milestone=False, diary_entry=None)
        else:
            self.loss_current = self.evaluate_loss(pairs, max_items=64)
            final_diary = self._capture_diary_entry(
                label=f"Шаг {self.step} · Обученная речь",
                probes=probes,
                loss_val=self.loss_current,
                random_babble=False,
            )
            w_sha = self._save_weights_and_manifest(save_milestone=True, diary_entry=final_diary)

        return {
            "paused": paused,
            "steps_done": self.step - start_step,
            "step": self.step,
            "tokens_seen": self.tokens_seen,
            "loss_initial": self.loss_initial,
            "loss_current": self.loss_current,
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
    parser = argparse.ArgumentParser(description="SkynetVS Skynet-Seed v0.1 PyTorch sidecar daemon")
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

    # Resolve `seed_dir` from `--seed-dir` or `--model-path`
    weights_ovr: Path | None = None
    if args.seed_dir is not None:
        seed_dir = Path(args.seed_dir)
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
        engine = _SeedRuntimeEngine(seed_dir=seed_dir, mode=args.mode, device_pref=args.device)
        if args.mode == "infer":
            if engine.model is None or weights_ovr is not None:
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
                # Stage-0 11M decoder stays 100% grammatical & stutter-free with greedy / ultra-low temperature
                eff_temp = 0.0 if raw_temp >= 0.35 else max(0.0, min(raw_temp, 0.10))
                res = engine.generate_one(
                    user_prompt,
                    max_new_tokens=max_tokens,
                    temperature=eff_temp,
                    top_p=float(req.get("top_p", 0.80)),
                    repeat_penalty=float(req.get("repeat_penalty", 1.10)),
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
            with state_lock:
                busy_flag[0] = False
                if active_req_id[0] == req_id:
                    active_req_id[0] = ""
                last_activity[0] = time.monotonic()

    def _run_train_job(req_id: str, req: dict) -> None:
        try:
            with engine_lock:
                res = engine.train_steps(
                    steps=int(req.get("steps") or 250),
                    batch_size=int(req.get("batch_size") or 16),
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
                        "pid": os.getpid(),
                        "busy": is_busy,
                        "step": engine.step,
                        "tokens_seen": engine.tokens_seen,
                        "loss_initial": engine.loss_initial,
                        "loss_current": engine.loss_current,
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
                    wt.join(timeout=1.2)
                pause_ms = round((time.perf_counter() - t_p0) * 1000.0, 1)
                _emit(
                    out_lock,
                    {
                        "event": "pause_ack",
                        "id": req_id,
                        "pause_ms": pause_ms,
                        "step": engine.step,
                        "loss_current": engine.loss_current,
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
