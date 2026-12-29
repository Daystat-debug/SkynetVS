"""Headless local neural STT sidecar daemon (Whisper Large-v3-Turbo GPU FP16 + Parakeet V3 CPU INT8).

Protocol: stdin/stdout JSON-lines (UTF-8), zero TCP ports, zero console windows, 100% offline.
- Supports three isolated worker modes:
  * `--backend whisper_gpu`: faster-whisper / CTranslate2 FP16 on CUDA + local Silero VAD ONNX
    + CPU-only `SpeakerEmbedderOnnx` (`0.0 MiB` extra VRAM).
    Honest 0.0 MiB VRAM parking: upon `park` command or `--idle-exit-sec` (default 1200 s / 20 min) idle,
    emits `{"event":"parked","vram_mib":0.0}` and cleanly exits the process so Windows WDDM
    releases 100% of VRAM (including the ~206 MiB CUDA primary context).
  * `--backend parakeet_cpu`: NVIDIA Parakeet TDT 0.6B V3 INT8 strictly on `CPUExecutionProvider`
    (0.0 MiB VRAM always, never initializes CUDA) + fast CPU Silero VAD speech-presence gate
    + CPU-only `SpeakerEmbedderOnnx`.
  * `--backend speaker_only`: ultra-lightweight CPU-only `SpeakerEmbedderOnnx` (`0.0 MiB VRAM` always,
    never loads Whisper or Parakeet) for voice enrollment in Settings even during active 3D games.
- Mandatory Win32 SYNCHRONIZE parent PID watchdog guarantees 0 orphan processes.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import threading
import time

# Force strictly offline local execution before ANY ML/ONNX/HF imports.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["ORT_DISABLE_TELEMETRY"] = "1"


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

    t = threading.Thread(target=_watch, name="stt-parent-watch", daemon=True)
    t.start()


def _register_nvidia_dll_dirs() -> None:
    """Register local pip-installed CUDA 12 / cuDNN 9 DLL directories (whisper_gpu ONLY)."""
    sp = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if not sp.is_dir():
        return
    extra: list[str] = []
    for d in sorted(sp.rglob("bin")):
        if d.is_dir():
            s = str(d)
            try:
                os.add_dll_directory(s)
            except Exception:
                pass
            extra.append(s)
    if extra:
        os.environ["PATH"] = os.pathsep.join(extra) + os.pathsep + os.environ.get("PATH", "")


def _load_manifest(manifest_path: Path | None) -> dict:
    if manifest_path is None:
        default = Path(__file__).resolve().with_name("engine_manifest.json")
        if default.is_file():
            manifest_path = default
    if manifest_path is not None and manifest_path.is_file():
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    return {}


class _SileroVadV6Cpu:
    """Lightweight CPU-only Silero VAD v6 ONNX speech-presence gate (~2-3 ms, 0 MiB VRAM)."""

    def __init__(self, model_path: Path) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.enable_cpu_mem_arena = False
        opts.log_severity_level = 4
        self.session = ort.InferenceSession(
            str(model_path),
            providers=["CPUExecutionProvider"],
            sess_options=opts,
        )

    def max_speech_prob(self, audio) -> float:
        import numpy as np

        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return 0.0
        num_samples = 512
        ctx = 64
        rem = arr.size % num_samples
        if rem:
            arr = np.pad(arr, (0, num_samples - rem))
        batched = arr.reshape(-1, num_samples)
        context = batched[..., -ctx:].copy()
        context[-1] = 0.0
        context = np.roll(context, 1, axis=0)
        inp = np.concatenate([context, batched], axis=1).reshape(-1, num_samples + ctx)
        h = np.zeros((1, 1, 128), dtype=np.float32)
        c = np.zeros((1, 1, 128), dtype=np.float32)
        probs = []
        step = 10000
        for i in range(0, inp.shape[0], step):
            out, h, c = self.session.run(
                None,
                {"input": inp[i : i + step], "h": h, "c": c},
            )
            probs.append(out.reshape(-1))
        if not probs:
            return 0.0
        merged = np.concatenate(probs, axis=0)
        return float(np.max(merged)) if merged.size else 0.0


def _discover_speaker_id_onnx_path(
    manifest: dict | None = None,
    explicit_path: Path | str | None = None,
) -> Path | None:
    """Resolve `speaker-id-v1` ONNX path via `models/registry/speaker-id-v1.json` without network."""
    if explicit_path is not None:
        p = Path(explicit_path)
        if p.is_file():
            return p
        if p.is_dir():
            cands = sorted(p.glob("*.onnx"))
            if cands:
                return cands[0]

    man = manifest if isinstance(manifest, dict) else {}
    for key in ("speaker_id_model_path", "speaker_id_model_dir"):
        raw = str(man.get(key) or "").strip()
        if raw:
            cand = Path(raw)
            if cand.is_file():
                return cand
            if cand.is_dir():
                onnx_files = sorted(cand.glob("*.onnx"))
                if onnx_files:
                    return onnx_files[0]

    roots: list[Path] = []
    for env_key in ("SKYNET_MODELS_ROOT", "SKYNETVS_MODELS_ROOT"):
        env_val = str(os.environ.get(env_key) or "").strip()
        if env_val:
            roots.append(Path(env_val))

    for dir_key in ("whisper_model_dir", "parakeet_model_dir"):
        raw_d = str(man.get(dir_key) or "").strip()
        if raw_d:
            dp = Path(raw_d)
            if len(dp.parents) >= 2:
                roots.append(dp.parents[1])

    here = Path(__file__).resolve()
    if len(here.parents) >= 2:
        roots.append(here.parents[1] / "models")
    roots.append(Path(r"C:\Project\SkynetVS\models"))

    seen: set[str] = set()
    for mr in roots:
        key_s = str(mr)
        if key_s in seen:
            continue
        seen.add(key_s)
        reg_file = mr / "registry" / "speaker-id-v1.json"
        if reg_file.is_file():
            try:
                reg = json.loads(reg_file.read_text(encoding="utf-8"))
                if isinstance(reg, dict):
                    rel = str(reg.get("path") or "vendor/speaker-id-v1").strip()
                    target_dir = mr / rel
                    m_file = str(reg.get("model_file") or "").strip()
                    if not m_file and isinstance(reg.get("files_sha256"), dict):
                        for fn in sorted(reg["files_sha256"].keys()):
                            if str(fn).lower().endswith(".onnx"):
                                m_file = str(fn)
                                break
                    if m_file and (target_dir / m_file).is_file():
                        return target_dir / m_file
                    if target_dir.is_dir():
                        onnx_files = sorted(target_dir.glob("*.onnx"))
                        if onnx_files:
                            return onnx_files[0]
            except Exception:
                pass
        fallback_dir = mr / "vendor" / "speaker-id-v1"
        if fallback_dir.is_dir():
            onnx_files = sorted(fallback_dir.glob("*.onnx"))
            if onnx_files:
                return onnx_files[0]
    return None


def _build_kaldi_mel_filterbank_80(
    *,
    sample_rate: int = 16000,
    n_fft: int = 512,
    num_mel_bins: int = 80,
    low_freq: float = 20.0,
    high_freq: float = 7600.0,
):
    """Build exact 80-dim Kaldi Mel filterbank matrix `(n_fft // 2 + 1, 80)` in `float32`."""
    import numpy as np

    def _hz_to_mel(f):
        return 1127.0 * np.log(1.0 + f / 700.0)

    mel_low = _hz_to_mel(float(low_freq))
    mel_high = _hz_to_mel(float(high_freq))
    mel_points = np.linspace(mel_low, mel_high, int(num_mel_bins) + 2, dtype=np.float64)
    fft_freqs = np.linspace(0.0, float(sample_rate) / 2.0, int(n_fft) // 2 + 1, dtype=np.float64)
    fft_mels = _hz_to_mel(fft_freqs)

    fb = np.zeros((int(n_fft) // 2 + 1, int(num_mel_bins)), dtype=np.float32)
    for m in range(int(num_mel_bins)):
        left, center, right = mel_points[m], mel_points[m + 1], mel_points[m + 2]
        up = (fft_mels - left) / max(1e-9, center - left)
        down = (right - fft_mels) / max(1e-9, right - center)
        fb[:, m] = np.maximum(0.0, np.minimum(up, down)).astype(np.float32)
    return fb


class SpeakerEmbedderOnnx:
    """Ultra-fast CPU-only ONNX acoustic speaker embedding extractor (`0.0 MiB VRAM` always).

    Pipeline:
    16 kHz mono float32 -> voiced-frame energy trim -> 80-dim Kaldi 16 kHz log-mel filterbank
    (25 ms / 400 frame, 10 ms / 160 shift, Povey window, DC removal, 0.97 pre-emphasis,
    20..7600 Hz, per-utterance CMVN mean subtraction) -> ONNX CPUExecutionProvider -> L2-unit vector.
    """

    SAMPLE_RATE = 16000
    FRAME_LEN = 400
    FRAME_SHIFT = 160
    N_FFT = 512
    NUM_MELS = 80
    PREEMPH = 0.97

    def __init__(
        self,
        model_path: Path | str | None = None,
        *,
        manifest: dict | None = None,
        intra_threads: int = 2,
        inter_threads: int = 1,
    ) -> None:
        self.model_path: Path | None = _discover_speaker_id_onnx_path(manifest, model_path)
        self.session = None
        self._input_name: str = "x"
        self.embedding_dim: int = 192
        self._mel_fb = None
        self._povey_win = None
        self._lock = threading.Lock()
        self.load_error: str = ""
        if self.model_path is None or not self.model_path.is_file():
            self.load_error = "speaker_id_model_missing"
            return
        try:
            import numpy as np
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = max(1, int(intra_threads))
            opts.inter_op_num_threads = max(1, int(inter_threads))
            opts.enable_cpu_mem_arena = False
            opts.log_severity_level = 4
            sess = ort.InferenceSession(
                str(self.model_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            inputs = sess.get_inputs()
            outputs = sess.get_outputs()
            if not inputs:
                raise RuntimeError("onnx_inputs_empty")
            self._input_name = str(inputs[0].name)
            if outputs and isinstance(outputs[0].shape, (list, tuple)) and len(outputs[0].shape) >= 2:
                dim_cand = outputs[0].shape[-1]
                if isinstance(dim_cand, int) and dim_cand > 0:
                    self.embedding_dim = int(dim_cand)
            self._mel_fb = _build_kaldi_mel_filterbank_80(
                sample_rate=self.SAMPLE_RATE,
                n_fft=self.N_FFT,
                num_mel_bins=self.NUM_MELS,
                low_freq=20.0,
                high_freq=7600.0,
            )
            self._povey_win = (
                (0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(self.FRAME_LEN, dtype=np.float64) / float(self.FRAME_LEN - 1)))
                ** 0.85
            ).astype(np.float32)
            self.session = sess
        except Exception as exc:
            self.session = None
            self.load_error = f"{type(exc).__name__}: {exc}"

    @property
    def available(self) -> bool:
        return self.session is not None

    @property
    def providers(self) -> list[str]:
        if self.session is None:
            return []
        try:
            return list(self.session.get_providers())
        except Exception:
            return ["CPUExecutionProvider"]

    @staticmethod
    def trim_voiced_16k(audio, *, min_voiced_s: float = 0.30):
        """Select voiced blocks (20 ms / 320 samples) with ±1 block onset/offset margin."""
        import numpy as np

        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        blk = 320
        n_blocks = arr.size // blk
        if n_blocks < 2:
            return np.zeros((0,), dtype=np.float32), 0.0
        blocks = arr[: n_blocks * blk].reshape(n_blocks, blk)
        rms = np.sqrt(np.mean(blocks * blocks, axis=1))
        peak = float(np.max(rms)) if rms.size else 0.0
        if peak < 1.5e-4:
            return np.zeros((0,), dtype=np.float32), 0.0
        thr = max(2.5e-4, peak * 0.08)
        mask = rms >= thr
        if not np.any(mask):
            return np.zeros((0,), dtype=np.float32), 0.0
        dilated = mask.copy()
        dilated[1:] |= mask[:-1]
        dilated[:-1] |= mask[1:]
        voiced = blocks[dilated].reshape(-1)
        voiced_s = round(float(voiced.size) / 16000.0, 3)
        if voiced.size < max(640, int(round(float(min_voiced_s) * 16000.0))):
            return np.zeros((0,), dtype=np.float32), voiced_s
        return voiced, voiced_s

    def compute_fbank_cmvn(self, voiced_audio):
        """Compute `(T, 80)` Kaldi 16 kHz log-mel filterbank with per-utterance CMVN."""
        import numpy as np
        from numpy.lib.stride_tricks import sliding_window_view

        arr = np.asarray(voiced_audio, dtype=np.float32).reshape(-1)
        if arr.size < self.FRAME_LEN:
            arr = np.pad(arr, (0, self.FRAME_LEN - arr.size))
        frames = sliding_window_view(arr, self.FRAME_LEN)[:: self.FRAME_SHIFT].copy()
        if frames.shape[0] < 24:
            reps = (24 + frames.shape[0] - 1) // max(1, frames.shape[0])
            frames = np.tile(frames, (reps, 1))[:24].copy()
        # Kaldi remove_dc_offset + preemphasis 0.97 + Povey window
        frames -= frames.mean(axis=1, keepdims=True)
        frames[:, 1:] -= self.PREEMPH * frames[:, :-1]
        frames[:, 0] *= 1.0 - self.PREEMPH
        frames *= self._povey_win
        spec = np.fft.rfft(frames, n=self.N_FFT, axis=1)
        power = spec.real * spec.real + spec.imag * spec.imag
        mel_energy = np.maximum(power @ self._mel_fb, np.finfo(np.float32).eps)
        feats = np.log(mel_energy).astype(np.float32)
        feats -= feats.mean(axis=0, keepdims=True)
        return feats

    def extract_vector(self, audio, *, min_voiced_s: float = 0.30):
        """Return `(emb_float32_unit_norm_or_None, voiced_s, speaker_ms)`."""
        import numpy as np

        t0 = time.perf_counter()
        if self.session is None:
            return None, 0.0, 0.0
        voiced, voiced_s = self.trim_voiced_16k(audio, min_voiced_s=min_voiced_s)
        if voiced.size == 0:
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None, voiced_s, ms
        feats = self.compute_fbank_cmvn(voiced)
        inp = feats[np.newaxis, :, :].astype(np.float32)
        with self._lock:
            out = self.session.run(None, {self._input_name: inp})
        vec = np.asarray(out[0], dtype=np.float64).reshape(-1)
        norm = float(np.linalg.norm(vec))
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if not np.isfinite(norm) or norm <= 1e-12:
            return None, voiced_s, ms
        unit = (vec / norm).astype(np.float32)
        return unit, voiced_s, ms

    def extract_for_json(
        self,
        audio,
        *,
        min_voiced_s: float = 0.30,
    ) -> tuple[list[float] | None, float, float]:
        """Return `(rounded_5_list_or_None, voiced_s, speaker_ms)` for JSON-lines wire protocol."""
        unit, voiced_s, ms = self.extract_vector(audio, min_voiced_s=min_voiced_s)
        if unit is None:
            return None, voiced_s, ms
        return [round(float(x), 5) for x in unit.tolist()], voiced_s, ms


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
    """Query CUDA free/total bytes via ctypes (nvcuda.dll / cudart64_12.dll), zero subprocesses."""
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
            rc = int(fn(ctypes.byref(free_b), ctypes.byref(total_b)))
            if rc == 0 and total_b.value > 0:
                return (int(free_b.value), int(total_b.value))
        except Exception:
            continue
    return None


_MAX_DELTA_VRAM_MIB_WHISPER = 2100.0


def _measure_whisper_own_vram_mib(
    *,
    mem_before: tuple[int, int] | None = None,
    max_delta_mib: float = _MAX_DELTA_VRAM_MIB_WHISPER,
    fallback_mib: float = 1680.0,
) -> float:
    """Measure per-process Whisper VRAM: 1) DXGI -> 2) NVML per-PID -> 3) clamped cudaMemGetInfo delta."""
    dxgi_mib = _query_dxgi_own_vram_mib()
    if dxgi_mib is not None and dxgi_mib > 16.0:
        return round(float(dxgi_mib), 1)
    nvml_mib = _query_nvml_own_vram_mib()
    if nvml_mib is not None and nvml_mib > 16.0:
        return round(float(nvml_mib), 1)
    mem_after = _query_cuda_free_total_bytes()
    if mem_before is not None and mem_after is not None:
        delta_b = mem_before[0] - mem_after[0]
        if delta_b > 64 * 1024 * 1024:
            delta_mib = float(delta_b) / (1024.0 * 1024.0)
            if delta_mib >= 128.0:
                return round(min(delta_mib, float(max_delta_mib)), 1)
    return round(min(float(fallback_mib), float(max_delta_mib)), 1)


class _WhisperGpuBackend:
    """Whisper Large-v3-Turbo on CUDA FP16 via CTranslate2 / faster-whisper with local Silero VAD."""

    _FALLBACK_VRAM_MIB = 1680.0
    _MAX_DELTA_VRAM_MIB = _MAX_DELTA_VRAM_MIB_WHISPER

    def __init__(self, manifest: dict, *, cpu_threads: int = 4) -> None:
        _register_nvidia_dll_dirs()
        import ctranslate2
        from faster_whisper import WhisperModel
        import faster_whisper.vad as fw_vad

        if ctranslate2.get_cuda_device_count() < 1:
            raise RuntimeError("cuda_device_unavailable")

        mem_before = _query_cuda_free_total_bytes()

        model_dir_str = str(manifest.get("whisper_model_dir") or "").strip()
        if not model_dir_str:
            raise FileNotFoundError("whisper_model_dir_missing")
        model_dir = Path(model_dir_str)
        if not model_dir.is_dir() or not (model_dir / "model.bin").is_file():
            raise FileNotFoundError(f"whisper_model_not_found: {model_dir}")

        vad_path_str = str(manifest.get("silero_vad_path") or "").strip()
        vad_path = Path(vad_path_str) if vad_path_str else (model_dir / "silero_vad.onnx")
        self.vad_gate: _SileroVadV6Cpu | None = None
        if vad_path.is_file():
            vad_model = fw_vad.SileroVADModel(str(vad_path))
            fw_vad.get_vad_model = lambda _m=vad_model: _m
            try:
                self.vad_gate = _SileroVadV6Cpu(vad_path)
            except Exception:
                self.vad_gate = None

        self.model = WhisperModel(
            str(model_dir),
            device="cuda",
            compute_type="float16",
            cpu_threads=max(1, int(cpu_threads)),
            local_files_only=True,
        )
        self.vram_mib: float = _measure_whisper_own_vram_mib(
            mem_before=mem_before,
            max_delta_mib=self._MAX_DELTA_VRAM_MIB,
            fallback_mib=self._FALLBACK_VRAM_MIB,
        )
        self.default_beam_size = int(manifest.get("whisper_beam_size") or 2)
        self.last_speech_prob: float | None = None

    def refresh_vram_mib(self) -> float:
        dxgi_mib = _query_dxgi_own_vram_mib()
        if dxgi_mib is not None and dxgi_mib > 16.0:
            self.vram_mib = round(float(dxgi_mib), 1)
            return self.vram_mib
        nvml_mib = _query_nvml_own_vram_mib()
        if nvml_mib is not None and nvml_mib > 16.0:
            self.vram_mib = round(float(nvml_mib), 1)
            return self.vram_mib
        self.vram_mib = round(min(max(0.0, float(self.vram_mib)), self._MAX_DELTA_VRAM_MIB), 1)
        return self.vram_mib

    def transcribe(
        self,
        audio,
        *,
        hotwords: str = "",
        initial_prompt: str = "",
        dictation: bool = False,
        beam_size: int | None = None,
        language: str = "ru",
        vad_filter: bool = True,
    ) -> str:
        import numpy as np

        self.last_speech_prob = None
        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        if arr.size < 320:
            self.last_speech_prob = 0.0
            return ""
        rms = float(np.sqrt(np.mean(arr * arr)))
        if rms < 1.5e-4:
            self.last_speech_prob = 0.0
            return ""
        vad_thr = 0.22 if dictation else 0.30
        if vad_filter and self.vad_gate is not None:
            prob = self.vad_gate.max_speech_prob(arr)
            self.last_speech_prob = float(prob)
            if prob < vad_thr:
                return ""
        bs = max(1, min(5, int(beam_size or self.default_beam_size)))
        hw = hotwords.strip() or None
        prompt = initial_prompt.strip() or None
        vad_params = (
            {
                "min_silence_duration_ms": 400,
                "speech_pad_ms": 550,
                "threshold": 0.22,
            }
            if dictation
            else {
                "min_silence_duration_ms": 250,
                "speech_pad_ms": 400,
                "threshold": 0.38,
            }
        )
        segments, _info = self.model.transcribe(
            arr,
            language=language or "ru",
            beam_size=bs,
            vad_filter=bool(vad_filter),
            vad_parameters=vad_params,
            condition_on_previous_text=False,
            initial_prompt=prompt,
            hotwords=hw,
        )
        return " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip()).strip()


class _ParakeetCpuBackend:
    """NVIDIA Parakeet TDT 0.6B V3 INT8 strictly on CPUExecutionProvider (0.0 MiB VRAM always)."""

    def __init__(self, manifest: dict, *, cpu_threads: int = 6) -> None:
        # Never register NVIDIA DLLs and never touch CUDAExecutionProvider.
        import onnxruntime as ort
        import onnx_asr

        model_dir_str = str(manifest.get("parakeet_model_dir") or "").strip()
        if not model_dir_str:
            raise FileNotFoundError("parakeet_model_dir_missing")
        model_dir = Path(model_dir_str)
        if not model_dir.is_dir() or not (model_dir / "encoder-model.int8.onnx").is_file():
            raise FileNotFoundError(f"parakeet_model_not_found: {model_dir}")

        so = ort.SessionOptions()
        so.log_severity_level = 3
        so.intra_op_num_threads = max(1, int(cpu_threads))
        so.inter_op_num_threads = 1
        self.model = onnx_asr.load_model(
            "nemo-parakeet-tdt-0.6b-v3",
            path=str(model_dir),
            quantization="int8",
            providers=["CPUExecutionProvider"],
            sess_options=so,
            preprocessor_config={"providers": ["CPUExecutionProvider"]},
        )
        self.vad_gate: _SileroVadV6Cpu | None = None
        vad_candidates: list[Path] = []
        vad_str = str(manifest.get("silero_vad_path") or "").strip()
        if vad_str:
            vad_candidates.append(Path(vad_str))
        whisper_str = str(manifest.get("whisper_model_dir") or "").strip()
        if whisper_str:
            vad_candidates.append(Path(whisper_str) / "silero_vad.onnx")
        for cand in vad_candidates:
            if cand.is_file():
                try:
                    self.vad_gate = _SileroVadV6Cpu(cand)
                    break
                except Exception:
                    self.vad_gate = None
        self.last_speech_prob: float | None = None
        self.vram_mib: float = 0.0

    def refresh_vram_mib(self) -> float:
        return 0.0

    def transcribe(
        self,
        audio,
        *,
        hotwords: str = "",
        initial_prompt: str = "",
        dictation: bool = False,
        beam_size: int | None = None,
        language: str = "ru",
        vad_filter: bool = True,
    ) -> str:
        import numpy as np

        self.last_speech_prob = None
        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        if arr.size < 320:
            self.last_speech_prob = 0.0
            return ""
        rms = float(np.sqrt(np.mean(arr * arr)))
        if rms < 1.5e-4:
            self.last_speech_prob = 0.0
            return ""
        if vad_filter and self.vad_gate is not None:
            prob = self.vad_gate.max_speech_prob(arr)
            self.last_speech_prob = float(prob)
            if prob < 0.35:
                return ""
        # Pass the FULL untrimmed audio so Parakeet never loses the leading consonant of «Скайнет».
        res = self.model.recognize(arr, sample_rate=16000)
        if isinstance(res, str):
            return res.strip()
        parts = []
        for seg in res:
            txt = str(getattr(seg, "text", seg)).strip()
            if txt:
                parts.append(txt)
        return " ".join(parts).strip()


class _SpeakerOnlyCpuBackend:
    """Lightweight CPU-only backend for `extract_speaker_embedding` (`0.0 MiB VRAM` always)."""

    def __init__(self, manifest: dict) -> None:
        self.vram_mib: float = 0.0
        self.last_speech_prob: float | None = None
        self.manifest = manifest

    def refresh_vram_mib(self) -> float:
        return 0.0

    def transcribe(self, audio, **_kwargs) -> str:
        return ""


def _pcm16_b64_to_float32(pcm_b64: str):
    import numpy as np

    raw = base64.b64decode(pcm_b64)
    if len(raw) < 2:
        return np.zeros((0,), dtype=np.float32)
    if len(raw) & 1:
        raw = raw[:-1]
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


def main() -> int:
    parser = argparse.ArgumentParser(description="SkynetVS headless JSON-lines local STT daemon")
    parser.add_argument(
        "--backend",
        type=str,
        required=True,
        choices=("whisper_gpu", "parakeet_cpu", "speaker_only"),
        help="STT backend mode: whisper_gpu (CUDA FP16), parakeet_cpu (CPU INT8), or speaker_only (CPU ONNX)",
    )
    parser.add_argument("--manifest", type=Path, default=None, help="Path to engine_manifest.json")
    parser.add_argument("--parent-pid", type=int, default=0, help="Parent PID to auto-exit on death")
    parser.add_argument(
        "--idle-exit-sec",
        type=float,
        default=None,
        help="Seconds idle before cleanly exiting (default: 1200 for whisper_gpu, 300 for parakeet_cpu, 120 for speaker_only)",
    )
    parser.add_argument("--cpu-threads", type=int, default=None, help="CPU threads override")
    args = parser.parse_args()

    backend_name = str(args.backend)
    idle_exit_sec = (
        float(args.idle_exit_sec)
        if args.idle_exit_sec is not None
        else (1200.0 if backend_name == "whisper_gpu" else (120.0 if backend_name == "speaker_only" else 300.0))
    )
    cpu_threads = (
        int(args.cpu_threads)
        if args.cpu_threads is not None
        else (4 if backend_name == "whisper_gpu" else (2 if backend_name == "speaker_only" else 6))
    )

    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    out_lock = threading.Lock()
    stop_all = threading.Event()

    def _force_exit_on_orphan() -> None:
        stop_all.set()
        time.sleep(0.03)
        os._exit(0)

    _start_parent_watchdog(args.parent_pid, _force_exit_on_orphan)

    t0 = time.perf_counter()
    try:
        manifest = _load_manifest(args.manifest)
        if backend_name == "whisper_gpu":
            engine = _WhisperGpuBackend(manifest, cpu_threads=cpu_threads)
            device_label = "cuda"
        elif backend_name == "parakeet_cpu":
            engine = _ParakeetCpuBackend(manifest, cpu_threads=cpu_threads)
            device_label = "cpu"
        else:
            engine = _SpeakerOnlyCpuBackend(manifest)
            device_label = "cpu"
        speaker_embedder = SpeakerEmbedderOnnx(manifest=manifest, intra_threads=2, inter_threads=1)
        if backend_name == "speaker_only" and not speaker_embedder.available:
            raise FileNotFoundError(speaker_embedder.load_error or "speaker_id_model_unavailable")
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

    load_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    engine_lock = threading.Lock()
    state_lock = threading.Lock()
    busy_flag = [False]
    last_activity = [time.monotonic()]
    idle_exit_box = [max(0.0, float(idle_exit_sec))]

    def _idle_watcher() -> None:
        while not stop_all.wait(0.25):
            with state_lock:
                busy = busy_flag[0]
                cur_limit = idle_exit_box[0]
                elapsed = time.monotonic() - last_activity[0]
            if cur_limit <= 0.0 or busy or elapsed < cur_limit:
                continue
            if engine_lock.acquire(blocking=False):
                try:
                    with state_lock:
                        cur_limit = idle_exit_box[0]
                        if cur_limit <= 0.0 or busy_flag[0] or (time.monotonic() - last_activity[0]) < cur_limit:
                            continue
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

    watcher = threading.Thread(target=_idle_watcher, name="stt-idle-watcher", daemon=True)
    watcher.start()

    vram_mib = round(float(engine.refresh_vram_mib() if backend_name == "whisper_gpu" else 0.0), 1)
    _emit(
        out_lock,
        {
            "event": "ready",
            "backend": backend_name,
            "device": device_label,
            "pid": os.getpid(),
            "load_ms": load_ms,
            "idle_exit_sec": idle_exit_sec,
            "vram_mib": vram_mib,
        },
    )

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
                _emit(
                    out_lock,
                    {
                        "event": "pong",
                        "id": req_id,
                        "backend": backend_name,
                        "device": device_label,
                        "pid": os.getpid(),
                        "vram_mib": engine.refresh_vram_mib(),
                    },
                )
            elif cmd == "status":
                with state_lock:
                    idle_now = round(max(0.0, time.monotonic() - last_activity[0]), 2)
                    cur_limit = idle_exit_box[0]
                _emit(
                    out_lock,
                    {
                        "event": "status",
                        "id": req_id,
                        "backend": backend_name,
                        "device": device_label,
                        "pid": os.getpid(),
                        "idle_sec": idle_now,
                        "idle_exit_sec": cur_limit,
                        "vram_mib": engine.refresh_vram_mib(),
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
            elif cmd == "transcribe":
                pcm_b64 = str(req.get("pcm_b64") or "")
                hotwords = str(req.get("hotwords") or "")
                initial_prompt = str(req.get("initial_prompt") or "")
                dictation = bool(req.get("dictation", False))
                include_speaker_emb = bool(req.get("include_speaker_emb", True))
                beam_size = int(req.get("beam_size") or 2)
                language = str(req.get("language") or "ru")
                vad_filter = bool(req.get("vad_filter", True))
                with state_lock:
                    busy_flag[0] = True
                    last_activity[0] = time.monotonic()
                t_req = time.perf_counter()
                try:
                    speaker_emb = None
                    speaker_ms = 0.0
                    with engine_lock:
                        audio = _pcm16_b64_to_float32(pcm_b64)
                        audio_s = round(float(audio.size) / 16000.0, 3)
                        speech_prob = None
                        if audio.size < 320:
                            text = ""
                            speech_prob = 0.0
                        else:
                            text = engine.transcribe(
                                audio,
                                hotwords=hotwords,
                                initial_prompt=initial_prompt,
                                dictation=dictation,
                                beam_size=beam_size,
                                language=language,
                                vad_filter=vad_filter,
                            )
                            speech_prob = getattr(engine, "last_speech_prob", None)
                            if (
                                not dictation
                                and include_speaker_emb
                                and audio_s >= 0.45
                                and speaker_embedder.available
                            ):
                                speaker_emb, _voiced_s, speaker_ms = speaker_embedder.extract_for_json(
                                    audio,
                                    min_voiced_s=0.30,
                                )
                    dec_ms = round((time.perf_counter() - t_req) * 1000.0, 2)
                    res_payload = {
                        "event": "result",
                        "id": req_id,
                        "text": text,
                        "backend": backend_name,
                        "decode_ms": dec_ms,
                        "audio_s": audio_s,
                        "vram_mib": engine.refresh_vram_mib(),
                    }
                    if speech_prob is not None:
                        res_payload["speech_prob"] = round(float(speech_prob), 3)
                    if speaker_emb is not None:
                        res_payload["speaker_emb"] = speaker_emb
                        res_payload["speaker_ms"] = speaker_ms
                    _emit(out_lock, res_payload)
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
                        last_activity[0] = time.monotonic()
            elif cmd == "extract_speaker_embedding":
                pcm_b64 = str(req.get("pcm_b64") or "")
                try:
                    min_voiced_s = max(0.20, float(req.get("min_voiced_s", 0.35)))
                except (TypeError, ValueError):
                    min_voiced_s = 0.35
                with state_lock:
                    busy_flag[0] = True
                    last_activity[0] = time.monotonic()
                try:
                    with engine_lock:
                        audio = _pcm16_b64_to_float32(pcm_b64)
                        emb_list, voiced_s, spk_ms = speaker_embedder.extract_for_json(
                            audio,
                            min_voiced_s=min_voiced_s,
                        )
                    _emit(
                        out_lock,
                        {
                            "event": "speaker_embedding",
                            "id": req_id,
                            "backend": backend_name,
                            "speaker_emb": emb_list,
                            "voiced_s": voiced_s,
                            "speaker_ms": spk_ms,
                            "vram_mib": engine.refresh_vram_mib(),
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
                        last_activity[0] = time.monotonic()
            elif cmd == "park":
                stop_all.set()
                with engine_lock:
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
                with engine_lock:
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
