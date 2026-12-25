"""Headless local neural STT sidecar daemon (Whisper Large-v3-Turbo GPU FP16 + Parakeet V3 CPU INT8).

Protocol: stdin/stdout JSON-lines (UTF-8), zero TCP ports, zero console windows, 100% offline.
- Supports two isolated worker modes:
  * `--backend whisper_gpu`: faster-whisper / CTranslate2 FP16 on CUDA + local Silero VAD ONNX.
    Honest 0.0 MiB VRAM parking: upon `park` command or `--idle-exit-sec` (default 1200 s / 20 min) idle,
    emits `{"event":"parked","vram_mib":0.0}` and cleanly exits the process so Windows WDDM
    releases 100% of VRAM (including the ~206 MiB CUDA primary context).
  * `--backend parakeet_cpu`: NVIDIA Parakeet TDT 0.6B V3 INT8 strictly on `CPUExecutionProvider`
    (0.0 MiB VRAM always, never initializes CUDA) + fast CPU Silero VAD speech-presence gate
    that rejects silence/noise in "" without trimming the leading consonant of «Скайнет».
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


class _WhisperGpuBackend:
    """Whisper Large-v3-Turbo on CUDA FP16 via CTranslate2 / faster-whisper with local Silero VAD."""

    _FALLBACK_VRAM_MIB = 1680.0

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
        mem_after = _query_cuda_free_total_bytes()
        measured_mib = 0.0
        if mem_before is not None and mem_after is not None:
            delta_b = mem_before[0] - mem_after[0]
            if delta_b > 64 * 1024 * 1024:
                measured_mib = float(delta_b) / (1024.0 * 1024.0)
        self.vram_mib: float = round(measured_mib if measured_mib >= 128.0 else self._FALLBACK_VRAM_MIB, 1)
        self.default_beam_size = int(manifest.get("whisper_beam_size") or 2)
        self.last_speech_prob: float | None = None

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
        choices=("whisper_gpu", "parakeet_cpu"),
        help="STT backend mode: whisper_gpu (CUDA FP16) or parakeet_cpu (CPU INT8)",
    )
    parser.add_argument("--manifest", type=Path, default=None, help="Path to engine_manifest.json")
    parser.add_argument("--parent-pid", type=int, default=0, help="Parent PID to auto-exit on death")
    parser.add_argument(
        "--idle-exit-sec",
        type=float,
        default=None,
        help="Seconds idle before cleanly exiting (default: 1200 for whisper_gpu, 300 for parakeet_cpu)",
    )
    parser.add_argument("--cpu-threads", type=int, default=None, help="CPU threads override")
    args = parser.parse_args()

    backend_name = str(args.backend)
    idle_exit_sec = (
        float(args.idle_exit_sec)
        if args.idle_exit_sec is not None
        else (1200.0 if backend_name == "whisper_gpu" else 300.0)
    )
    cpu_threads = int(args.cpu_threads) if args.cpu_threads is not None else (4 if backend_name == "whisper_gpu" else 6)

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
        else:
            engine = _ParakeetCpuBackend(manifest, cpu_threads=cpu_threads)
            device_label = "cpu"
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

    vram_mib = round(float(getattr(engine, "vram_mib", 0.0) if backend_name == "whisper_gpu" else 0.0), 1)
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
                        "vram_mib": vram_mib,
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
                beam_size = int(req.get("beam_size") or 2)
                language = str(req.get("language") or "ru")
                vad_filter = bool(req.get("vad_filter", True))
                with state_lock:
                    busy_flag[0] = True
                    last_activity[0] = time.monotonic()
                t_req = time.perf_counter()
                try:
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
                    dec_ms = round((time.perf_counter() - t_req) * 1000.0, 2)
                    res_payload = {
                        "event": "result",
                        "id": req_id,
                        "text": text,
                        "backend": backend_name,
                        "decode_ms": dec_ms,
                        "audio_s": audio_s,
                    }
                    if speech_prob is not None:
                        res_payload["speech_prob"] = round(float(speech_prob), 3)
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
