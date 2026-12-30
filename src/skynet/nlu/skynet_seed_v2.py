"""Offline supervisor, nursery manager, and immutable checkpoint freezer for `Skynet-Seed v0.1`.

Pure Python stdlib (0 `torch` / `numpy` imports in `src/skynet/`).
Launches `ops/skynet_seed_daemon.py` strictly via `SkynetVSEngine.exe --role core` (`0` child `python.exe`),
stores growing nursery weights & Growth Diary R42-cleanly in:
  `runtime-<profile>/skynet_seed_nursery/skynet-seed-v0.1/`
and freezes immutable versioned checkpoints in:
  `runtime-<profile>/skynet_seed_nursery/skynet-seed-v0.1-stepNNNN-<sha12>/`
with `0` mutations to `foundation-*` and `0` mutations to `C:\\Project\\SkynetVS\\models\\registry\\*.json`.
"""
from __future__ import annotations

import atexit
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import threading
import time
from typing import Callable

from skynet import profile as skynet_profile
from .skynet_seed_curriculum_v2 import (
    DEFAULT_SEED_MODEL_ID,
    NURSERY_SUBDIR,
    STAGE0_BENCHMARK_PROBES,
    build_stage0_seed_curriculum_v2,
    load_teacher_lessons_v2,
    seed_nursery_root_dir,
)
from .skynet_seed_tokenizer_v2 import (
    DEFAULT_STAGE0_VOCAB_SIZE,
    SkynetSeedTokenizerV1,
    _check_safe_file_target,
)
from .vram_governor_v2 import (
    ENGINE_HOST_FILENAME,
    _is_verified_engine_host_exe,
    discover_engine_host_exe,
)

DEFAULT_SEED_RUNTIME_MANIFEST = Path(
    r"D:\SkynetVS-Lab\desktop-b-runtime\seed-engine-v1\engine_manifest.json"
)
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_CANCEL_POLL_S = 0.03

_ACTIVE_TRAINERS_LOCK = threading.Lock()
_ACTIVE_TRAINERS: set["SkynetSeedTrainerClientV1"] = set()


def discover_seed_engine_manifest() -> Path | None:
    """Locate `seed-engine-v1/engine_manifest.json` offline."""
    env_dir = os.environ.get("SKYNETVS_SEED_ENGINE_DIR")
    if env_dir is not None:
        raw = str(env_dir).strip()
        if not raw or raw.lower() in ("0", "off", "none", "disabled"):
            return None
        p = Path(raw)
        cand = p if p.is_file() else (p / "engine_manifest.json")
        return cand if cand.is_file() else None

    model_roots: list[Path] = []
    if skynet_profile.INSTALLED_MODELS_ROOT is not None:
        model_roots.append(Path(skynet_profile.INSTALLED_MODELS_ROOT))
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        model_roots.append(Path(local_appdata) / "SkynetVS-Models" / "lab")
    for mr in model_roots:
        ptr = mr / "seed-engine-v1.json"
        if ptr.is_file():
            try:
                doc = json.loads(ptr.read_text(encoding="utf-8"))
                man = Path(str(doc.get("manifest") or ""))
                if man.is_file():
                    return man
            except Exception:
                pass

    if DEFAULT_SEED_RUNTIME_MANIFEST.is_file():
        return DEFAULT_SEED_RUNTIME_MANIFEST
    return None


def resolve_seed_engine_host_exe(assets_root: Path | None = None) -> Path | None:
    """Locate SHA-256-verified `SkynetVSEngine.exe` (including Lab stand fallback during dev/check runs)."""
    direct = discover_engine_host_exe(assets_root=assets_root)
    if direct is not None:
        return direct
    if os.environ.get("SKYNETVS_ENGINE_HOST_EXE") is not None:
        return None
    lab_root = Path(r"D:\SkynetVS-Lab")
    try:
        if lab_root.is_dir():
            stands = sorted(
                (p for p in lab_root.iterdir() if p.is_dir() and p.name.startswith("Desktop") and "-Lab-" in p.name),
                key=lambda p: p.name,
                reverse=True,
            )
            for st in stands:
                cand = st / "assets" / ENGINE_HOST_FILENAME
                if _is_verified_engine_host_exe(cand):
                    return cand
    except OSError:
        pass
    return None


def build_seed_engine_launch_cmd(
    py_exe: Path,
    daemon_py: Path,
    daemon_args: list[str],
    *,
    assets_root: Path | None = None,
) -> tuple[list[str], bool]:
    """Build subprocess argv strictly via `SkynetVSEngine.exe --python-exe <...> --role core -- -I -B -X utf8 ...`."""
    tail = ["-I", "-B", "-X", "utf8", str(daemon_py), *(str(a) for a in daemon_args)]
    host_exe = resolve_seed_engine_host_exe(assets_root=assets_root)
    if host_exe is not None:
        return (
            [str(host_exe), "--python-exe", str(py_exe), "--role", "core", "--", *tail],
            True,
        )
    return ([str(py_exe), *tail], False)


def _atomic_write_bytes(path: Path, raw: bytes) -> None:
    _check_safe_file_target(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _check_safe_file_target(path.parent)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    _check_safe_file_target(tmp)
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def prepare_seed_nursery_files(
    profile_path: Path,
    *,
    model_id: str = DEFAULT_SEED_MODEL_ID,
    vocab_size: int = DEFAULT_STAGE0_VOCAB_SIZE,
    retrain_tokenizer: bool = False,
) -> dict[str, object]:
    """Prepare R42-clean nursery directory (`tokenizer.json`, `curriculum_cache.jsonl`, `benchmark_probes.json`)."""
    sdir = seed_nursery_root_dir(profile_path, model_id)
    _check_safe_file_target(sdir)
    sdir.mkdir(parents=True, exist_ok=True)

    base_lessons = build_stage0_seed_curriculum_v2()
    teacher_lessons = load_teacher_lessons_v2(profile_path, model_id=model_id)

    curr_lines = [
        json.dumps(x.to_dict(), ensure_ascii=False, separators=(",", ":"))
        for x in base_lessons
    ]
    _atomic_write_bytes(sdir / "curriculum_cache.jsonl", ("\n".join(curr_lines) + "\n").encode("utf-8"))

    probes_doc = [
        {
            "probe_id": p.probe_id,
            "title_ru": p.title_ru,
            "user_text": p.user_text,
            "expected_intent": p.expected_intent,
        }
        for p in STAGE0_BENCHMARK_PROBES
    ]
    _atomic_write_bytes(
        sdir / "benchmark_probes.json",
        (json.dumps(probes_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )

    tok_path = sdir / "tokenizer.json"
    if retrain_tokenizer or not tok_path.is_file():
        all_samples = [x.format_training_sample() for x in (*base_lessons, *teacher_lessons)]
        tok = SkynetSeedTokenizerV1.train_from_texts(all_samples, vocab_size=int(vocab_size))
        tok.save(tok_path)
    else:
        tok = SkynetSeedTokenizerV1.load(tok_path)

    return {
        "seed_dir": sdir,
        "tokenizer_path": tok_path,
        "vocab_size": tok.vocab_size,
        "actual_vocab_size": tok.actual_vocab_size,
        "chars_per_token": tok.chars_per_token([x.assistant_text for x in base_lessons]),
        "base_lessons_count": len(base_lessons),
        "teacher_lessons_count": len(teacher_lessons),
    }


def list_frozen_seed_checkpoints(profile_path: Path) -> list[dict[str, object]]:
    """List immutable frozen checkpoints `skynet-seed-v0.1-stepNNNN-<sha12>` in `runtime-<profile>/skynet_seed_nursery/`."""
    rt = skynet_profile.runtime_dir(Path(profile_path)) / NURSERY_SUBDIR
    if not rt.is_dir():
        return []
    out: list[dict[str, object]] = []
    try:
        for child in sorted(rt.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name == DEFAULT_SEED_MODEL_ID:
                continue
            if not child.name.startswith("skynet-seed-"):
                continue
            man_p = child / "seed_manifest.json"
            if not man_p.is_file():
                continue
            try:
                _check_safe_file_target(man_p)
                doc = json.loads(man_p.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    out.append(
                        {
                            "id": str(doc.get("id") or child.name),
                            "display_name": str(doc.get("display_name") or child.name),
                            "step": int(doc.get("step") or 0),
                            "loss_current": float(doc.get("loss_current") or 0.0),
                            "weights_sha256": str(doc.get("weights_sha256") or ""),
                            "path": str(child),
                        }
                    )
            except Exception:
                continue
    except OSError:
        return []
    return out


class SkynetSeedTrainerClientV1:
    """Supervises the cold `Skynet-Seed v0.1` trainer daemon (`SkynetVSEngine.exe --role core`)."""

    def __init__(
        self,
        profile_path: Path,
        *,
        model_id: str = DEFAULT_SEED_MODEL_ID,
        manifest_path: Path | None = None,
        assets_root: Path | None = None,
        idle_exit_sec: float = 180.0,
        device: str = "auto",
    ) -> None:
        self.profile_path = Path(profile_path)
        self.model_id = str(model_id or DEFAULT_SEED_MODEL_ID)
        self._explicit_manifest = manifest_path
        self._assets_root = assets_root
        self._idle_exit_sec = max(0.0, float(idle_exit_sec))
        self._device = str(device or "auto").strip().lower()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._reader_thread: threading.Thread | None = None
        self._ready_event = threading.Event()
        self._ready_info: dict = {}
        self._waiters_lock = threading.Lock()
        self._waiters: dict[str, queue.Queue] = {}
        self._closed = False
        self._last_pid: int = 0
        self._worker_pid: int = 0
        self._hosted_by_engine_exe: bool = False
        self._last_vram_mib: float = 0.0
        self._last_temp_c: float | None = None
        self._training_active: bool = False
        with _ACTIVE_TRAINERS_LOCK:
            _ACTIVE_TRAINERS.add(self)

    @property
    def seed_dir(self) -> Path:
        return seed_nursery_root_dir(self.profile_path, self.model_id)

    @property
    def pid(self) -> int:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return int(self._proc.pid)
            return self._last_pid

    @property
    def worker_pid(self) -> int:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return self._worker_pid or int(self._proc.pid)
            return self._worker_pid or self._last_pid

    @property
    def hosted_by_engine_exe(self) -> bool:
        with self._lock:
            return bool(self._hosted_by_engine_exe)

    @property
    def vram_mib(self) -> float:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                return 0.0
            return round(float(self._last_vram_mib), 1)

    @property
    def gpu_temp_c(self) -> float | None:
        with self._lock:
            return self._last_temp_c

    @property
    def is_training(self) -> bool:
        with self._lock:
            return bool(self._training_active and self._proc is not None and self._proc.poll() is None)

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def _resolve_launch_spec(self) -> tuple[Path, Path, Path] | None:
        man_path = self._explicit_manifest or discover_seed_engine_manifest()
        if man_path is None or not man_path.is_file():
            return None
        try:
            doc = json.loads(man_path.read_text(encoding="utf-8"))
            py_exe = Path(str(doc.get("python_exe") or ""))
            daemon_py = Path(str(doc.get("daemon_script") or ""))
            if not py_exe.is_file() or not daemon_py.is_file():
                return None
            return (py_exe, daemon_py, man_path)
        except Exception:
            return None

    def available(self) -> bool:
        return self._resolve_launch_spec() is not None

    def _reader_loop(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                evt = str(msg.get("event") or "")
                req_id = str(msg.get("id") or "")
                if evt in ("ready", "fatal"):
                    self._ready_info = msg
                    if evt == "ready":
                        with self._lock:
                            if msg.get("pid"):
                                self._worker_pid = int(msg["pid"])
                            if isinstance(msg.get("vram_mib"), (int, float)):
                                self._last_vram_mib = round(float(msg["vram_mib"]), 1)
                            if isinstance(msg.get("gpu_temp_c"), (int, float)):
                                self._last_temp_c = round(float(msg["gpu_temp_c"]), 1)
                    self._ready_event.set()
                    continue
                if isinstance(msg.get("vram_mib"), (int, float)):
                    with self._lock:
                        self._last_vram_mib = round(float(msg["vram_mib"]), 1)
                if isinstance(msg.get("gpu_temp_c"), (int, float)):
                    with self._lock:
                        self._last_temp_c = round(float(msg["gpu_temp_c"]), 1)
                if evt == "parked":
                    with self._lock:
                        self._last_vram_mib = 0.0
                        self._training_active = False
                if req_id:
                    with self._waiters_lock:
                        q = self._waiters.get(req_id)
                    if q is not None:
                        q.put(msg)
        except Exception:
            pass
        finally:
            self._ready_event.set()
            with self._lock:
                if self._proc is proc:
                    self._last_vram_mib = 0.0
                    self._training_active = False
            with self._waiters_lock:
                for q in self._waiters.values():
                    q.put({"event": "eof"})

    @staticmethod
    def _shutdown_proc(proc: subprocess.Popen | None, *, cmd: str = "shutdown", timeout_s: float = 3.0) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                try:
                    proc.stdin.write(json.dumps({"cmd": cmd, "id": cmd}) + "\n")
                    proc.stdin.flush()
                except OSError:
                    pass
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=timeout_s)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=1.5)
            elif proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
        finally:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass

    def _stop_process(self, *, cmd: str = "shutdown", timeout_s: float = 3.0) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._last_vram_mib = 0.0
            self._training_active = False
        self._shutdown_proc(proc, cmd=cmd, timeout_s=timeout_s)

    def ensure_started(self, *, timeout_s: float = 45.0) -> bool:
        stale: subprocess.Popen | None = None
        with self._lock:
            if self._closed:
                return False
            if self._proc is not None:
                if (
                    self._proc.poll() is None
                    and self._ready_event.is_set()
                    and self._ready_info.get("event") == "ready"
                ):
                    return True
                if self._proc.poll() is not None or self._ready_event.is_set():
                    stale = self._proc
                    self._proc = None
                    self._last_vram_mib = 0.0
        if stale is not None:
            self._shutdown_proc(stale, cmd="shutdown", timeout_s=1.0)

        with self._lock:
            if self._closed:
                return False
            if self._proc is None or self._proc.poll() is not None:
                spec = self._resolve_launch_spec()
                if spec is None:
                    return False
                py_exe, daemon_py, man_path = spec
                self._ready_event.clear()
                self._ready_info = {}
                self._last_vram_mib = 0.0
                sdir = self.seed_dir
                sdir.mkdir(parents=True, exist_ok=True)
                daemon_args = [
                    "--mode",
                    "train",
                    "--backend",
                    "own_seed",
                    "--manifest",
                    str(man_path),
                    "--seed-dir",
                    str(sdir),
                    "--device",
                    self._device,
                    "--parent-pid",
                    str(os.getpid()),
                    "--idle-exit-sec",
                    str(self._idle_exit_sec),
                ]
                cmd, hosted = build_seed_engine_launch_cmd(
                    py_exe,
                    daemon_py,
                    daemon_args,
                    assets_root=self._assets_root,
                )
                self._hosted_by_engine_exe = bool(hosted)
                env = dict(os.environ)
                env["PYTHONIOENCODING"] = "utf-8"
                env["HF_HUB_OFFLINE"] = "1"
                env["TRANSFORMERS_OFFLINE"] = "1"
                env["ORT_DISABLE_TELEMETRY"] = "1"
                if self._device == "cpu":
                    env["CUDA_VISIBLE_DEVICES"] = ""
                try:
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(daemon_py.parent),
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        bufsize=1,
                        env=env,
                        creationflags=_CREATE_NO_WINDOW,
                    )
                except OSError:
                    return False
                self._proc = proc
                self._last_pid = int(proc.pid)
                self._worker_pid = 0
                t = threading.Thread(
                    target=self._reader_loop,
                    args=(proc,),
                    name="skynet-seed-trainer",
                    daemon=True,
                )
                self._reader_thread = t
                t.start()

        deadline = time.monotonic() + max(5.0, float(timeout_s))
        while time.monotonic() < deadline:
            if self._ready_event.wait(timeout=0.05):
                if self._ready_info.get("event") == "ready":
                    return True
                self._stop_process(cmd="shutdown", timeout_s=1.0)
                return False
        self._stop_process(cmd="shutdown", timeout_s=1.0)
        return False

    def _send_line(self, payload: dict) -> bool:
        line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return False
            try:
                proc.stdin.write(line)
                proc.stdin.flush()
                return True
            except OSError:
                return False

    def init_from_scratch(
        self,
        *,
        seed: int = 20261230,
        vocab_size: int = DEFAULT_STAGE0_VOCAB_SIZE,
        timeout_s: float = 60.0,
    ) -> dict[str, object]:
        """Train fresh BPE `tokenizer.json` from scratch and initialize random `SkynetSeedTransformerV1` (`Step 0`)."""
        prep = prepare_seed_nursery_files(
            self.profile_path,
            model_id=self.model_id,
            vocab_size=vocab_size,
            retrain_tokenizer=True,
        )
        if not self.ensure_started(timeout_s=timeout_s):
            err = str(self._ready_info.get("error") or "seed_daemon_start_failed")
            return {"ok": False, "error": err}

        req_id = f"init-{secrets.token_hex(4)}"
        q: queue.Queue = queue.Queue()
        with self._waiters_lock:
            self._waiters[req_id] = q
        try:
            if not self._send_line({"cmd": "init_from_scratch", "id": req_id, "seed": int(seed)}):
                return {"ok": False, "error": "send_failed"}
            msg = q.get(timeout=max(10.0, float(timeout_s)))
            if msg.get("event") == "inited":
                return {
                    "ok": True,
                    "vocab_size": prep["vocab_size"],
                    "actual_vocab_size": prep["actual_vocab_size"],
                    "chars_per_token": prep["chars_per_token"],
                    "pid": self.pid,
                    "worker_pid": self.worker_pid,
                    "hosted_by_engine_exe": self.hosted_by_engine_exe,
                    **msg,
                }
            return {"ok": False, "error": str(msg.get("error") or msg.get("event") or "init_failed")}
        except queue.Empty:
            return {"ok": False, "error": "init_timeout"}
        finally:
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def train_steps(
        self,
        *,
        steps: int = 320,
        batch_size: int = 20,
        lr: float = 6e-4,
        diary_milestones: list[int] | None = None,
        temp_override_c: float | None = None,
        on_progress: Callable[[dict], None] | None = None,
        timeout_s: float = 300.0,
    ) -> dict[str, object]:
        """Run `steps` real AdamW gradient steps on `<|intent|>...<|eos|>`, streaming progress & Growth Diary."""
        prepare_seed_nursery_files(
            self.profile_path,
            model_id=self.model_id,
            retrain_tokenizer=False,
        )
        if not (self.seed_dir / "weights_latest.pt").is_file():
            init_res = self.init_from_scratch()
            if not init_res.get("ok"):
                return init_res
        elif not self.ensure_started(timeout_s=45.0):
            err = str(self._ready_info.get("error") or "seed_daemon_start_failed")
            return {"ok": False, "error": err}

        req_id = f"tr-{secrets.token_hex(4)}"
        q: queue.Queue = queue.Queue()
        with self._waiters_lock:
            self._waiters[req_id] = q

        with self._lock:
            self._training_active = True
        try:
            payload: dict[str, object] = {
                "cmd": "train_steps",
                "id": req_id,
                "steps": max(1, int(steps)),
                "batch_size": max(4, int(batch_size)),
                "lr": float(lr),
            }
            if diary_milestones is not None:
                payload["diary_milestones"] = [int(x) for x in diary_milestones]
            if temp_override_c is not None:
                payload["temp_override_c"] = float(temp_override_c)
            if not self._send_line(payload):
                return {"ok": False, "error": "send_failed"}

            deadline = time.monotonic() + max(15.0, float(timeout_s))
            while True:
                rem = deadline - time.monotonic()
                if rem <= 0.0:
                    self.pause_async()
                    return {"ok": False, "error": "train_timeout"}
                try:
                    msg = q.get(timeout=min(0.1, rem))
                except queue.Empty:
                    continue
                evt = str(msg.get("event") or "")
                if evt == "train_progress":
                    if on_progress is not None:
                        on_progress(msg)
                elif evt in ("train_done", "train_paused"):
                    return {
                        "ok": True,
                        "pid": self.pid,
                        "worker_pid": self.worker_pid,
                        "hosted_by_engine_exe": self.hosted_by_engine_exe,
                        **msg,
                    }
                elif evt in ("error", "eof"):
                    return {"ok": False, "error": str(msg.get("error") or evt)}
        finally:
            with self._lock:
                self._training_active = False
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def pause_async(self) -> bool:
        """Non-blocking instant `< 100 ms` batch pause signal (triggered on UI Pause, mic speech, or game)."""
        return self._send_line({"cmd": "pause", "id": f"p-{secrets.token_hex(3)}"})

    def pause(self, timeout_s: float = 1.5) -> dict[str, object]:
        """Synchronous `< 100 ms` pause returning measured `pause_ms` latency."""
        if not self.is_running():
            return {"ok": True, "pause_ms": 0.0, "already_stopped": True}
        req_id = f"pa-{secrets.token_hex(4)}"
        q: queue.Queue = queue.Queue()
        with self._waiters_lock:
            self._waiters[req_id] = q
        t0 = time.perf_counter()
        try:
            if not self._send_line({"cmd": "pause", "id": req_id}):
                return {"ok": False, "error": "send_failed"}
            msg = q.get(timeout=max(0.2, float(timeout_s)))
            wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {
                "ok": True,
                "pause_ms": float(msg.get("pause_ms") or wall_ms),
                "wall_ms": wall_ms,
                "step": int(msg.get("step") or 0),
            }
        except queue.Empty:
            return {"ok": False, "error": "pause_timeout"}
        finally:
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def park(self) -> dict[str, object]:
        """Park trainer process cleanly -> `0.0 MiB VRAM`."""
        if not self.is_running():
            return {"event": "parked", "vram_mib": 0.0}
        self._stop_process(cmd="park", timeout_s=3.0)
        return {"event": "parked", "backend": "own_seed", "vram_mib": 0.0}

    def park_async(self) -> bool:
        if not self.is_running():
            return False
        threading.Thread(target=self.park, name="skynet-seed-park", daemon=True).start()
        return True

    def close(self) -> None:
        with self._lock:
            self._closed = True
        self._stop_process(cmd="shutdown", timeout_s=2.5)

    def freeze_checkpoint(self) -> dict[str, object]:
        """Freeze an immutable versioned release `skynet-seed-v0.1-stepNNNN-<sha12>/` (never overwriting old ones)."""
        sdir = self.seed_dir
        man_p = sdir / "seed_manifest.json"
        w_p = sdir / "weights_latest.pt"
        tok_p = sdir / "tokenizer.json"
        if not (man_p.is_file() and w_p.is_file() and tok_p.is_file()):
            return {"ok": False, "error": "seed_not_initialized"}
        _check_safe_file_target(man_p)
        _check_safe_file_target(w_p)
        _check_safe_file_target(tok_p)

        mdoc = json.loads(man_p.read_text(encoding="utf-8"))
        step = int(mdoc.get("step") or 0)
        w_bytes = w_p.read_bytes()
        full_sha = hashlib.sha256(w_bytes).hexdigest()
        sha12 = full_sha[:12]

        ckpt_id = f"skynet-seed-v0.1-step{step:04d}-{sha12}"
        dest_dir = sdir.parent / ckpt_id
        _check_safe_file_target(dest_dir)
        if dest_dir.exists():
            return {
                "ok": True,
                "already_existed": True,
                "checkpoint_id": ckpt_id,
                "path": str(dest_dir),
                "step": step,
                "weights_sha256": full_sha,
            }

        dest_dir.mkdir(parents=True, exist_ok=False)
        w_name = f"weights_step{step:04d}.pt"
        _atomic_write_bytes(dest_dir / w_name, w_bytes)
        shutil.copyfile(tok_p, dest_dir / "tokenizer.json")
        diary_p = sdir / "growth_diary.json"
        if diary_p.is_file():
            shutil.copyfile(diary_p, dest_dir / "growth_diary.json")

        frozen_man = dict(mdoc)
        frozen_man["id"] = ckpt_id
        frozen_man["display_name"] = f"Skynet-Seed v0.1 (шаг {step})"
        frozen_man["badge_label"] = "Skynet-Seed v0.1 · Своя сеть"
        frozen_man["weights_file"] = w_name
        frozen_man["weights_sha256"] = full_sha
        frozen_man["immutable_checkpoint"] = True
        frozen_man["frozen_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        _atomic_write_bytes(
            dest_dir / "seed_manifest.json",
            (json.dumps(frozen_man, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        return {
            "ok": True,
            "already_existed": False,
            "checkpoint_id": ckpt_id,
            "path": str(dest_dir),
            "step": step,
            "weights_sha256": full_sha,
        }

    def read_nursery_state(self) -> dict[str, object]:
        """Read R42 nursery status (`seed_manifest.json`, `growth_diary.json`, lessons, frozen checkpoints & GPU)."""
        sdir = self.seed_dir
        man_p = sdir / "seed_manifest.json"
        diary_p = sdir / "growth_diary.json"
        base_cnt = len(build_stage0_seed_curriculum_v2())
        teacher_cnt = len(load_teacher_lessons_v2(self.profile_path, model_id=self.model_id))
        frozen = list_frozen_seed_checkpoints(self.profile_path)

        initialized = man_p.is_file() and (sdir / "weights_latest.pt").is_file()
        mdoc: dict = {}
        if initialized:
            try:
                mdoc = json.loads(man_p.read_text(encoding="utf-8"))
            except Exception:
                mdoc = {}
        diary_entries: list[dict] = []
        if diary_p.is_file():
            try:
                raw_d = json.loads(diary_p.read_text(encoding="utf-8"))
                if isinstance(raw_d, list):
                    diary_entries = raw_d
            except Exception:
                diary_entries = []

        return {
            "initialized": initialized,
            "seed_dir": str(sdir),
            "id": str(mdoc.get("id") or self.model_id),
            "display_name": str(mdoc.get("display_name") or "Skynet-Seed v0.1"),
            "badge_label": str(mdoc.get("badge_label") or "Skynet-Seed v0.1 · Своя сеть"),
            "architecture": str(mdoc.get("architecture") or "SkynetSeedTransformerV1 · RoPE-GQA-SwiGLU"),
            "params_count": int(mdoc.get("params_count") or 0),
            "step": int(mdoc.get("step") or 0),
            "tokens_seen": int(mdoc.get("tokens_seen") or 0),
            "loss_initial": float(mdoc.get("loss_initial") or 0.0),
            "loss_current": float(mdoc.get("loss_current") or 0.0),
            "base_lessons_count": base_cnt,
            "teacher_lessons_count": teacher_cnt,
            "diary_entries": diary_entries,
            "frozen_checkpoints": frozen,
            "training_active": self.is_training,
            "daemon_running": self.is_running(),
            "vram_mib": self.vram_mib,
            "gpu_temp_c": self.gpu_temp_c,
            "pid": self.pid,
            "hosted_by_engine_exe": self.hosted_by_engine_exe,
            "engine_available": self.available(),
        }


def pause_all_active_seed_trainers() -> int:
    with _ACTIVE_TRAINERS_LOCK:
        trainers = list(_ACTIVE_TRAINERS)
    paused = 0
    for tr in trainers:
        if tr.is_running():
            if tr.pause_async():
                paused += 1
    return paused


def pause_all_active_seed_trainers_sync(timeout_s: float = 1.5) -> int:
    """Synchronously wait for active Seed trainers to finish their current micro-batch and atomically write `weights_latest.pt`."""
    with _ACTIVE_TRAINERS_LOCK:
        trainers = list(_ACTIVE_TRAINERS)
    paused = 0
    for tr in trainers:
        if tr.is_running():
            res = tr.pause(timeout_s=timeout_s)
            if res.get("ok"):
                paused += 1
    return paused


def park_all_active_seed_trainers() -> int:
    with _ACTIVE_TRAINERS_LOCK:
        trainers = list(_ACTIVE_TRAINERS)
    parked = 0
    for tr in trainers:
        if tr.is_running():
            if tr.park_async():
                parked += 1
    return parked


def park_all_active_seed_trainers_sync() -> int:
    """Synchronously park all running Seed trainers to `0.0 MiB VRAM` (flushing active micro-batch to `weights_latest.pt` first)."""
    with _ACTIVE_TRAINERS_LOCK:
        trainers = list(_ACTIVE_TRAINERS)
    parked = 0
    for tr in trainers:
        if tr.is_running():
            tr.park()
            parked += 1
    return parked


def _close_all_seed_trainers() -> None:
    with _ACTIVE_TRAINERS_LOCK:
        trainers = list(_ACTIVE_TRAINERS)
    for tr in trainers:
        try:
            tr.close()
        except Exception:
            pass


atexit.register(_close_all_seed_trainers)
