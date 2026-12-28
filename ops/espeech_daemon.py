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
                    _emit(out_lock, {"event": "auto_parked", "parked": True, "vram": stats})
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
                _emit(out_lock, {"event": "bg_warmed", "warmup_ms": bg_w_ms, "vram": engine.vram_stats()})
                continue

            if cmd == "park":
                with engine_lock:
                    stats = engine.park_to_ram() if engine.use_cuda else engine.vram_stats()
                    _trim_working_set()
                with state_lock:
                    last_activity[0] = time.monotonic()
                _emit(out_lock, {"event": "parked", "id": req_id, "parked": engine.is_parked, "vram": stats})
                continue

            if cmd == "wake":
                with engine_lock:
                    w_stats = engine.wake_to_gpu() if (engine.use_cuda and engine.is_parked) else {"wake_to_gpu_ms": 0.0}
                with state_lock:
                    cpu_auto_parked[0] = False
                    last_activity[0] = time.monotonic()
                _emit(
                    out_lock,
                    {
                        "event": "woke",
                        "id": req_id,
                        "parked": bool(engine.is_parked),
                        "wake_ms": float(w_stats.get("wake_to_gpu_ms", 0.0)),
                        "vram": engine.vram_stats(),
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
                    _emit(
                        out_lock,
                        {
                            "event": "done",
                            "id": req_id,
                            "cancelled": was_cancelled,
                            "chunks": sent_chunks,
                            "total_ms": total_ms,
                            "parked": bool(engine.is_parked),
                            "vram": engine.vram_stats(),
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
            "vram": engine.vram_stats(),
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
                _emit(
                    out_lock,
                    {
                        "event": "pong",
                        "id": req_id,
                        "device": engine.active_device,
                        "pid": os.getpid(),
                        "parked": bool(engine.is_parked),
                        "vram": engine.vram_stats(),
                    },
                )
            elif cmd == "status":
                with state_lock:
                    cur_idle = idle_park_box[0]
                _emit(
                    out_lock,
                    {
                        "event": "status",
                        "id": req_id,
                        "device": engine.active_device,
                        "pid": os.getpid(),
                        "parked": bool(engine.is_parked),
                        "idle_park_sec": cur_idle,
                        "vram": engine.vram_stats(),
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
                _emit(out_lock, {"event": "bye", "id": req_id, "vram": engine.vram_stats()})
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
