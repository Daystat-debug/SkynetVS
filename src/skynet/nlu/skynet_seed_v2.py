"""Offline supervisor, nursery manager, checkpoint freezer, Arena evaluator & 5th operational log for `Skynet-Seed`.

Pure Python stdlib (0 `torch` / `numpy` imports in `src/skynet/`).
Launches `ops/skynet_seed_daemon.py` strictly via `SkynetVSEngine.exe --role core` (`0` child `python.exe`),
stores growing nursery weights & Growth Diary R42-cleanly in:
  `runtime-<profile>/skynet_seed_nursery/skynet-seed-v0.1/`
freezes/pins/deletes/restores versioned checkpoints (`.trash/` non-blocking undo) in:
  `runtime-<profile>/skynet_seed_nursery/skynet-seed-v0.1-stepNNNN-<sha12>/`
and writes the 5th DLP-sanitized daily operational log to:
  `runtime-<profile>/logs/seed_training_YYYY-MM-DD.log`
with `0` mutations to `foundation-*` and `0` mutations to `C:\\Project\\SkynetVS\\models\\registry\\*.json`.
"""
from __future__ import annotations

import atexit
from collections import deque
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable

from skynet import profile as skynet_profile
from .cognitive_core_v2 import normalize_persona_gender_ru
from .cognitive_memory_v2 import check_memory_secret_dlp_v2
from .self_diag_v2 import sanitize_diag_context_v2
from .skynet_seed_curriculum_v2 import (
    DEFAULT_SEED_MODEL_ID,
    NURSERY_SUBDIR,
    STAGE0_BENCHMARK_PROBES,
    build_stage0_seed_curriculum_v2,
    expand_lessons_for_training_v2,
    format_seed_training_sample_v2,
    load_teacher_lessons_v2,
    seed_nursery_root_dir,
)
from .skynet_seed_tokenizer_v2 import (
    DEFAULT_STAGE0_VOCAB_SIZE,
    LEGACY_STAGE0_VOCAB_SIZE,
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
SEED_LAB_GUIDE_FILENAME = "seed-lab-guide.md"
SEED_TRAINING_LOG_PREFIX = "seed_training"
SEED_STEP_INCREMENT = 320
SEED_THERMOSTAT_C = 58
_TRASH_SUBDIR = ".trash"
_TRASH_META_FILENAME = ".trash_meta.json"
_TRASH_TTL_SEC = 600.0

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_CANCEL_POLL_S = 0.03

_ACTIVE_TRAINERS_LOCK = threading.Lock()
_ACTIVE_TRAINERS: set["SkynetSeedTrainerClientV1"] = set()

# ---------------------------------------------------------------------------
# 5th Daily Operational Log (`runtime-<profile>/logs/seed_training_YYYY-MM-DD.log`, R42 + DLP)
# ---------------------------------------------------------------------------

_SEED_LOG_LOCK = threading.Lock()
_SEED_LOG_BUFFERS: dict[str, deque[str]] = {}
_SEED_LOG_SEQ: int = 0
_SEED_LOG_MAX_LINES = 300
_SEED_LOG_MAX_BYTES = 2 * 1024 * 1024
_DAILY_SEED_LOG_RE = re.compile(r"^seed_training_(\d{4}-\d{2}-\d{2})\.log$")
_QUOTED_SPAN_DLP_RE = re.compile(r"«([^»]+)»")


def _resolve_seed_log_base_dir(profile_path: Path | None = None, base_dir: Path | None = None) -> Path | None:
    if base_dir is not None:
        cand = Path(base_dir)
    elif profile_path is not None:
        cand = skynet_profile.runtime_dir(Path(profile_path))
    else:
        return None
    if not cand.is_absolute() or ".." in cand.parts:
        return None
    for part in cand.parts:
        if part.lower().startswith("foundation-"):
            return None
    try:
        _check_safe_file_target(cand)
    except ValueError:
        return None
    return cand


def sanitize_seed_log_message_v2(message: str) -> str:
    """Apply strict multi-layer DLP redaction before writing to `seed_training_YYYY-MM-DD.log`."""
    flat = " ".join(str(message or "").splitlines()).strip()
    if not flat:
        return ""
    sanitized = sanitize_diag_context_v2(flat, max_chars=800)

    def _scrub_quote(m: re.Match[str]) -> str:
        inner = m.group(1)
        if check_memory_secret_dlp_v2(inner) is not None:
            return "«<REDACTED_DLP>»"
        return m.group(0)

    sanitized = _QUOTED_SPAN_DLP_RE.sub(_scrub_quote, sanitized)
    if check_memory_secret_dlp_v2(sanitized) is not None:
        # Redact long digit/secret tokens if an unquoted secret remained
        sanitized = re.sub(r"\b[0-9]{12,19}\b", "<REDACTED_NUM>", sanitized)
        sanitized = re.sub(r"\b[A-Za-z0-9_+/=-]{24,}\b", "<REDACTED_SECRET>", sanitized)
    return " ".join(sanitized.splitlines()).strip()


def _read_trace_retention_days(base_rt: Path) -> int:
    prefs = base_rt / "trace_prefs.json"
    if not prefs.is_file():
        return 7
    try:
        _check_safe_file_target(prefs)
        doc = json.loads(prefs.read_text(encoding="utf-8"))
        val = doc.get("retention_days") if isinstance(doc, dict) else None
        if type(val) is int and val in (5, 7, 30):
            return val
    except Exception:
        pass
    return 7


def _prune_old_seed_training_logs_locked(logs_dir: Path, retention_days: int, today_d: date) -> int:
    if not logs_dir.is_dir():
        return 0
    max_age = max(0, int(retention_days) - 1)
    removed = 0
    try:
        for child in list(logs_dir.iterdir()):
            m = _DAILY_SEED_LOG_RE.fullmatch(child.name)
            if not m or not child.is_file():
                continue
            try:
                _check_safe_file_target(child)
                f_date = datetime.strptime(m.group(1), "%Y-%m-%d").date()
            except ValueError:
                continue
            if (today_d - f_date).days > max_age:
                try:
                    child.unlink()
                    removed += 1
                except OSError:
                    pass
    except OSError:
        pass
    return removed


def record_seed_training_log(
    profile_path: Path | None,
    tag: str,
    message: str,
    *,
    base_dir: Path | None = None,
) -> str:
    """Append a DLP-filtered operational event to `runtime-<profile>/logs/seed_training_YYYY-MM-DD.log`."""
    global _SEED_LOG_SEQ
    base_rt = _resolve_seed_log_base_dir(profile_path=profile_path, base_dir=base_dir)
    clean_tag = str(tag or "[SEED]").strip()
    clean_msg = sanitize_seed_log_message_v2(message)
    now_t = time.time()
    lt = time.localtime(now_t)
    ms = int((now_t - int(now_t)) * 1000.0) % 1000
    line = f"{lt.tm_hour:02d}:{lt.tm_min:02d}:{lt.tm_sec:02d}.{ms:03d} {clean_tag} {clean_msg}"

    with _SEED_LOG_LOCK:
        _SEED_LOG_SEQ += 1
        if base_rt is None:
            return line
        buf_key = str(base_rt).lower()
        buf = _SEED_LOG_BUFFERS.get(buf_key)
        if buf is None:
            buf = deque(maxlen=_SEED_LOG_MAX_LINES)
            _SEED_LOG_BUFFERS[buf_key] = buf
        buf.append(line)

        try:
            logs_dir = base_rt / "logs"
            _check_safe_file_target(logs_dir)
            logs_dir.mkdir(parents=True, exist_ok=True)
            _check_safe_file_target(logs_dir)
            today_str = f"{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"
            today_d = date(lt.tm_year, lt.tm_mon, lt.tm_mday)
            daily_path = logs_dir / f"{SEED_TRAINING_LOG_PREFIX}_{today_str}.log"
            _check_safe_file_target(daily_path)

            if daily_path.exists():
                try:
                    sz = daily_path.stat().st_size
                except OSError:
                    sz = 0
                if sz > _SEED_LOG_MAX_BYTES:
                    raw = daily_path.read_bytes()
                    keep = raw[-(_SEED_LOG_MAX_BYTES // 2) :]
                    nl = keep.find(b"\n")
                    if nl >= 0:
                        keep = keep[nl + 1 :]
                    _atomic_write_bytes(daily_path, keep + (line + "\n").encode("utf-8"))
                    _prune_old_seed_training_logs_locked(logs_dir, _read_trace_retention_days(base_rt), today_d)
                    return line

            with daily_path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
            _prune_old_seed_training_logs_locked(logs_dir, _read_trace_retention_days(base_rt), today_d)
        except (OSError, ValueError):
            pass
    return line


def get_seed_training_log_seq() -> int:
    with _SEED_LOG_LOCK:
        return _SEED_LOG_SEQ


def list_seed_training_daily_logs(
    profile_path: Path | None = None,
    *,
    base_dir: Path | None = None,
) -> list[tuple[str, Path]]:
    base_rt = _resolve_seed_log_base_dir(profile_path=profile_path, base_dir=base_dir)
    if base_rt is None:
        return []
    logs_dir = base_rt / "logs"
    if not logs_dir.is_dir():
        return []
    items: list[tuple[str, Path]] = []
    try:
        for child in logs_dir.iterdir():
            m = _DAILY_SEED_LOG_RE.fullmatch(child.name)
            if not m or not child.is_file():
                continue
            try:
                _check_safe_file_target(child)
                datetime.strptime(m.group(1), "%Y-%m-%d")
            except ValueError:
                continue
            items.append((m.group(1), child))
    except OSError:
        return []
    items.sort(key=lambda pair: pair[0], reverse=True)
    return items


def read_seed_training_daily_log(
    date_str: str,
    *,
    tail_lines: int = 400,
    profile_path: Path | None = None,
    base_dir: Path | None = None,
) -> str:
    try:
        datetime.strptime(str(date_str or ""), "%Y-%m-%d")
    except ValueError:
        return ""
    base_rt = _resolve_seed_log_base_dir(profile_path=profile_path, base_dir=base_dir)
    if base_rt is None:
        return ""
    target = base_rt / "logs" / f"{SEED_TRAINING_LOG_PREFIX}_{date_str}.log"
    if not target.is_file():
        return ""
    try:
        _check_safe_file_target(target)
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, ValueError):
        return ""
    if tail_lines > 0 and len(lines) > tail_lines:
        lines = lines[-tail_lines:]
    return "\n".join(lines)


def tail_seed_training_log(
    count: int = _SEED_LOG_MAX_LINES,
    *,
    profile_path: Path | None = None,
    base_dir: Path | None = None,
) -> list[str]:
    n = max(0, int(count))
    if n == 0:
        return []
    base_rt = _resolve_seed_log_base_dir(profile_path=profile_path, base_dir=base_dir)
    if base_rt is None:
        return []
    with _SEED_LOG_LOCK:
        buf = _SEED_LOG_BUFFERS.get(str(base_rt).lower())
        if buf:
            items = list(buf)
            return items[-n:] if len(items) > n else items
    lt = time.localtime()
    today_str = f"{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"
    disk_txt = read_seed_training_daily_log(today_str, tail_lines=n, base_dir=base_rt)
    return disk_txt.splitlines() if disk_txt else []


def format_seed_training_log_text(
    count: int = _SEED_LOG_MAX_LINES,
    *,
    profile_path: Path | None = None,
    base_dir: Path | None = None,
) -> str:
    return "\n".join(tail_seed_training_log(count, profile_path=profile_path, base_dir=base_dir))


def clear_seed_training_log(
    profile_path: Path | None = None,
    *,
    base_dir: Path | None = None,
) -> None:
    global _SEED_LOG_SEQ
    base_rt = _resolve_seed_log_base_dir(profile_path=profile_path, base_dir=base_dir)
    with _SEED_LOG_LOCK:
        if base_rt is not None:
            _SEED_LOG_BUFFERS.pop(str(base_rt).lower(), None)
        else:
            _SEED_LOG_BUFFERS.clear()
        _SEED_LOG_SEQ += 1


# ---------------------------------------------------------------------------
# Engine Discovery, Live `.md` Guide Renderer & Checkpoint Manager
# ---------------------------------------------------------------------------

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


def load_seed_lab_guide_template(assets_root: Path | None = None) -> str:
    """Load `seed-lab-guide.md` from packaged `_internal/assets` (`SkynetVS.exe`) or `docs/desktop/seed-lab-guide.md`."""
    candidates: list[Path] = []
    if assets_root is not None:
        ar = Path(assets_root)
        candidates.append(ar / SEED_LAB_GUIDE_FILENAME)
        candidates.append(ar.parent / "assets" / SEED_LAB_GUIDE_FILENAME)
    try:
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "_internal" / "assets" / SEED_LAB_GUIDE_FILENAME)
        candidates.append(exe_dir / "assets" / SEED_LAB_GUIDE_FILENAME)
    except Exception:
        pass
    try:
        repo_root = Path(__file__).resolve().parents[3]
        candidates.append(repo_root / "docs" / "desktop" / SEED_LAB_GUIDE_FILENAME)
    except Exception:
        pass

    for cand in candidates:
        try:
            if cand.is_file():
                _check_safe_file_target(cand)
                return cand.read_text(encoding="utf-8")
        except Exception:
            continue
    return ""


def render_seed_lab_guide_markdown(
    nursery_state: dict[str, object] | None = None,
    profile_path: Path | None = None,
    *,
    assets_root: Path | None = None,
) -> str:
    """Render `seed-lab-guide.md` replacing all live `{{...}}` placeholders from runtime state."""
    st = nursery_state if isinstance(nursery_state, dict) else {}
    tmpl = load_seed_lab_guide_template(assets_root=assets_root)
    if not tmpl:
        return ""
    model_name = str(st.get("display_name") or "Skynet-Seed v0.1")
    vocab_sz = int(st.get("vocab_size") or DEFAULT_STAGE0_VOCAB_SIZE)
    default_params = 11_015_040 if vocab_sz <= LEGACY_STAGE0_VOCAB_SIZE else 12_587_904
    params_cnt = int(st.get("params_count") or default_params)
    params_m = f"{(params_cnt / 1_000_000.0):.2f}"
    base_cnt = int(st.get("base_lessons_count") or len(build_stage0_seed_curriculum_v2()))
    teacher_cnt = int(st.get("teacher_lessons_count") or 0)
    if profile_path is not None:
        nursery_dir = str(skynet_profile.runtime_dir(Path(profile_path)) / NURSERY_SUBDIR)
    elif st.get("seed_dir"):
        nursery_dir = str(Path(str(st["seed_dir"])).parent)
    else:
        nursery_dir = f"runtime-<профиль>\\{NURSERY_SUBDIR}"

    replacements = {
        "{{MODEL_NAME}}": model_name,
        "{{PARAMS_M}}": params_m,
        "{{VOCAB_SIZE}}": str(vocab_sz),
        "{{BASE_LESSONS_COUNT}}": str(base_cnt),
        "{{TEACHER_LESSONS_COUNT}}": str(teacher_cnt),
        "{{STEP_INCREMENT}}": str(SEED_STEP_INCREMENT),
        "{{THERMOSTAT_C}}": str(SEED_THERMOSTAT_C),
        "{{LIVE_NURSERY_PATH}}": nursery_dir,
    }
    rendered = tmpl
    for ph, val in replacements.items():
        rendered = rendered.replace(ph, val)
    return rendered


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
        expanded_rows = expand_lessons_for_training_v2((*base_lessons, *teacher_lessons))
        all_samples = [
            format_seed_training_sample_v2(
                r["user_text"],
                r["intent_tag"],
                r["assistant_text"],
                system_tag=r["system_tag"],
            )
            for r in expanded_rows
        ]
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


def _compute_dir_size_mib(folder: Path) -> float:
    total_b = 0
    try:
        for f in folder.rglob("*"):
            if f.is_file() and not f.is_symlink():
                total_b += f.stat().st_size
    except OSError:
        pass
    return round(float(total_b) / (1024.0 * 1024.0), 2)


def _validate_frozen_checkpoint_dir(profile_path: Path, checkpoint_id: str) -> tuple[Path, Path] | None:
    cid = str(checkpoint_id or "").strip()
    if not cid or cid == DEFAULT_SEED_MODEL_ID or not cid.startswith("skynet-seed-"):
        return None
    if "/" in cid or "\\" in cid or ".." in cid:
        return None
    nursery_root = skynet_profile.runtime_dir(Path(profile_path)) / NURSERY_SUBDIR
    if not nursery_root.is_dir():
        return None
    target = nursery_root / cid
    try:
        _check_safe_file_target(nursery_root)
        _check_safe_file_target(target)
        if target.exists() and target.resolve().parent != nursery_root.resolve():
            return None
    except (OSError, ValueError):
        return None
    return (nursery_root, target)


def list_frozen_seed_checkpoints(profile_path: Path) -> list[dict[str, object]]:
    """List frozen checkpoints `skynet-seed-v0.1-stepNNNN-<sha12>` with `size_mib` and `pinned: bool`."""
    rt = skynet_profile.runtime_dir(Path(profile_path)) / NURSERY_SUBDIR
    if not rt.is_dir():
        return []
    out: list[dict[str, object]] = []
    try:
        for child in sorted(rt.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name == DEFAULT_SEED_MODEL_ID or child.name.startswith("."):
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
                    cfg_d = doc.get("config") if isinstance(doc.get("config"), dict) else {}
                    vsz = int(doc.get("vocab_size") or cfg_d.get("vocab_size") or LEGACY_STAGE0_VOCAB_SIZE)
                    out.append(
                        {
                            "id": str(doc.get("id") or child.name),
                            "display_name": str(doc.get("display_name") or child.name),
                            "step": int(doc.get("step") or 0),
                            "loss_current": float(doc.get("loss_current") or 0.0),
                            "val_loss_current": float(doc.get("val_loss_current") or 0.0),
                            "vocab_size": vsz,
                            "size_mib": _compute_dir_size_mib(child),
                            "pinned": bool(doc.get("pinned", False)),
                            "weights_sha256": str(doc.get("weights_sha256") or ""),
                            "path": str(child),
                        }
                    )
            except Exception:
                continue
    except OSError:
        return []
    return out


def set_checkpoint_pinned(profile_path: Path, checkpoint_id: str, pinned: bool) -> bool:
    """Pin or unpin a frozen checkpoint in `seed_manifest.json` (`0` modal dialogs, R42-clean)."""
    pair = _validate_frozen_checkpoint_dir(profile_path, checkpoint_id)
    if pair is None:
        return False
    _nursery_root, target = pair
    man_p = target / "seed_manifest.json"
    if not target.is_dir() or not man_p.is_file():
        return False
    try:
        _check_safe_file_target(man_p)
        doc = json.loads(man_p.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            return False
        doc["pinned"] = bool(pinned)
        _atomic_write_bytes(
            man_p,
            (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        return True
    except Exception:
        return False


def _prune_checkpoint_trash(trash_root: Path, *, keep_token: str = "") -> None:
    if not trash_root.is_dir():
        return
    now_ts = time.time()
    try:
        for entry in list(trash_root.iterdir()):
            if entry.name == keep_token or not entry.is_dir():
                continue
            try:
                _check_safe_file_target(entry)
                age = now_ts - entry.stat().st_mtime
                if age > _TRASH_TTL_SEC:
                    shutil.rmtree(entry, ignore_errors=True)
            except Exception:
                continue
    except OSError:
        pass


def delete_frozen_checkpoint(profile_path: Path, checkpoint_id: str) -> dict[str, object] | None:
    """Move a frozen checkpoint to `runtime-<profile>/skynet_seed_nursery/.trash/` for instant 10 s Undo."""
    pair = _validate_frozen_checkpoint_dir(profile_path, checkpoint_id)
    if pair is None:
        return None
    nursery_root, target = pair
    man_p = target / "seed_manifest.json"
    if not target.is_dir() or not man_p.is_file():
        return None
    try:
        _check_safe_file_target(man_p)
        doc = json.loads(man_p.read_text(encoding="utf-8"))
    except Exception:
        doc = {}

    disp = str(doc.get("display_name") or target.name)
    step = int(doc.get("step") or 0)
    sz_mib = _compute_dir_size_mib(target)

    trash_root = nursery_root / _TRASH_SUBDIR
    try:
        _check_safe_file_target(trash_root)
        trash_root.mkdir(parents=True, exist_ok=True)
        _check_safe_file_target(trash_root)
        trash_token = f"{target.name}--{int(time.time() * 1000)}-{secrets.token_hex(3)}"
        trash_dest = trash_root / trash_token
        _check_safe_file_target(trash_dest)
        os.replace(target, trash_dest)
        meta_doc = {
            "checkpoint_id": target.name,
            "display_name": disp,
            "step": step,
            "deleted_ts": time.time(),
        }
        _atomic_write_bytes(
            trash_dest / _TRASH_META_FILENAME,
            (json.dumps(meta_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        _prune_checkpoint_trash(trash_root, keep_token=trash_token)
        record_seed_training_log(
            profile_path,
            "[SEED · ЧЕКПОИНТ]",
            f"action=deleted checkpoint_id={target.name} step={step} size_mib={sz_mib}",
        )
        return {
            "checkpoint_id": target.name,
            "trash_token": trash_token,
            "display_name": disp,
            "step": step,
            "size_mib": sz_mib,
        }
    except Exception:
        return None


def restore_deleted_checkpoint(profile_path: Path, trash_token: str) -> bool:
    """Atomically restore a deleted frozen checkpoint from `.trash/<trash_token>`."""
    tok = str(trash_token or "").strip()
    if not tok or "/" in tok or "\\" in tok or ".." in tok:
        return False
    nursery_root = skynet_profile.runtime_dir(Path(profile_path)) / NURSERY_SUBDIR
    trash_root = nursery_root / _TRASH_SUBDIR
    trash_dir = trash_root / tok
    if not trash_dir.is_dir():
        return False
    try:
        _check_safe_file_target(nursery_root)
        _check_safe_file_target(trash_root)
        _check_safe_file_target(trash_dir)
        if trash_dir.resolve().parent != trash_root.resolve():
            return False
        meta_p = trash_dir / _TRASH_META_FILENAME
        ckpt_id = ""
        if meta_p.is_file():
            _check_safe_file_target(meta_p)
            mdoc = json.loads(meta_p.read_text(encoding="utf-8"))
            ckpt_id = str(mdoc.get("checkpoint_id") or "").strip()
        if not ckpt_id and "--" in tok:
            ckpt_id = tok.split("--", 1)[0].strip()
        pair = _validate_frozen_checkpoint_dir(profile_path, ckpt_id)
        if pair is None:
            return False
        _, restore_dest = pair
        if restore_dest.exists():
            return False
        if meta_p.is_file():
            try:
                meta_p.unlink()
            except OSError:
                pass
        os.replace(trash_dir, restore_dest)
        record_seed_training_log(
            profile_path,
            "[SEED · ЧЕКПОИНТ]",
            f"action=restored checkpoint_id={ckpt_id}",
        )
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Checkpoint Arena Evaluator (`А vs Б` Side-by-Side on Unseen Questions)
# ---------------------------------------------------------------------------

def list_arena_checkpoint_targets(profile_path: Path) -> list[dict[str, object]]:
    """Return available comparison targets (Step-0 / milestones, frozen checkpoints, and live `Skynet-Seed`)."""
    sdir = seed_nursery_root_dir(profile_path, DEFAULT_SEED_MODEL_ID)
    targets: list[dict[str, object]] = []

    ms0 = sdir / "milestones" / "step_000000.pt"
    if ms0.is_file() and (sdir / "tokenizer.json").is_file():
        targets.append(
            {
                "target_id": "milestone:step_000000.pt",
                "label": "Шаг 0 · Рождение (случайные веса)",
                "seed_dir": str(sdir),
                "weights_path": str(ms0),
                "step": 0,
            }
        )

    for ck in sorted(list_frozen_seed_checkpoints(profile_path), key=lambda d: (int(d.get("step") or 0), str(d.get("id") or ""))):
        ck_dir = Path(str(ck["path"]))
        man_p = ck_dir / "seed_manifest.json"
        w_file = ""
        if man_p.is_file():
            try:
                w_file = str(json.loads(man_p.read_text(encoding="utf-8")).get("weights_file") or "")
            except Exception:
                w_file = ""
        w_path = (ck_dir / w_file) if w_file else (ck_dir / f"weights_step{int(ck['step']):04d}.pt")
        if w_path.is_file():
            pin_star = "★ " if ck.get("pinned") else ""
            targets.append(
                {
                    "target_id": str(ck["id"]),
                    "label": f"{pin_star}{ck['display_name']} (Loss {float(ck['loss_current']):.2f})",
                    "seed_dir": str(ck_dir),
                    "weights_path": str(w_path),
                    "step": int(ck["step"]),
                }
            )

    w_live = sdir / "weights_latest.pt"
    man_live = sdir / "seed_manifest.json"
    if w_live.is_file() and (sdir / "tokenizer.json").is_file():
        live_step = 0
        live_loss = 0.0
        if man_live.is_file():
            try:
                md = json.loads(man_live.read_text(encoding="utf-8"))
                live_step = int(md.get("step") or 0)
                live_loss = float(md.get("loss_current") or 0.0)
            except Exception:
                pass
        targets.append(
            {
                "target_id": DEFAULT_SEED_MODEL_ID,
                "label": f"Текущая сеть · Skynet-Seed (шаг {live_step}, Loss {live_loss:.2f})",
                "seed_dir": str(sdir),
                "weights_path": str(w_live),
                "step": live_step,
            }
        )
    return targets


def _run_single_arena_probe(
    *,
    seed_dir: Path,
    weights_path: Path,
    model_label: str,
    question: str,
    voice_gender: str,
    assets_root: Path | None = None,
    timeout_s: float = 45.0,
) -> dict[str, object]:
    man_path = discover_seed_engine_manifest()
    if man_path is None or not man_path.is_file():
        return {"ok": False, "label": model_label, "error": "seed_engine_unavailable"}
    try:
        mdoc = json.loads(man_path.read_text(encoding="utf-8"))
        py_exe = Path(str(mdoc.get("python_exe") or ""))
        daemon_py = Path(str(mdoc.get("daemon_script") or ""))
        if not py_exe.is_file() or not daemon_py.is_file():
            return {"ok": False, "label": model_label, "error": "seed_daemon_missing"}
    except Exception as exc:
        return {"ok": False, "label": model_label, "error": str(exc)}

    daemon_args = [
        "--mode",
        "infer",
        "--backend",
        "own_seed",
        "--manifest",
        str(man_path),
        "--seed-dir",
        str(seed_dir),
        "--model-path",
        str(weights_path),
        "--model-label",
        model_label,
        "--parent-pid",
        str(os.getpid()),
        "--idle-exit-sec",
        "30",
    ]
    cmd, hosted = build_seed_engine_launch_cmd(py_exe, daemon_py, daemon_args, assets_root=assets_root)
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env["ORT_DISABLE_TELEMETRY"] = "1"

    proc: subprocess.Popen | None = None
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
        assert proc.stdout is not None and proc.stdin is not None
        deadline = time.monotonic() + max(10.0, float(timeout_s))
        ready_ok = False
        while time.monotonic() < deadline:
            ln = proc.stdout.readline()
            if not ln:
                break
            try:
                msg = json.loads(ln.strip())
            except json.JSONDecodeError:
                continue
            if msg.get("event") == "ready":
                ready_ok = True
                break
            if msg.get("event") == "fatal":
                return {"ok": False, "label": model_label, "error": str(msg.get("error") or "fatal")}
        if not ready_ok:
            return {"ok": False, "label": model_label, "error": "arena_ready_timeout"}

        req = {
            "cmd": "generate",
            "id": "arena-1",
            "prompt": question,
            "voice_gender": voice_gender,
            "max_tokens": 96,
            "temperature": 0.0,
        }
        proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        proc.stdin.flush()

        while time.monotonic() < deadline:
            ln = proc.stdout.readline()
            if not ln:
                break
            try:
                msg = json.loads(ln.strip())
            except json.JSONDecodeError:
                continue
            evt = str(msg.get("event") or "")
            if evt == "done":
                eff_g = "male" if str(voice_gender).lower() in ("m", "male", "м") else "female"
                raw_txt = str(msg.get("text") or "").strip()
                clean_txt = normalize_persona_gender_ru(raw_txt, gender=eff_g) if raw_txt else ""
                return {
                    "ok": True,
                    "label": model_label,
                    "hosted_by_engine_exe": hosted,
                    "text": clean_txt,
                    "predicted_intent": str(msg.get("predicted_intent") or ""),
                    "calc_used": bool(msg.get("calc_used", False)),
                    "tokens": int(msg.get("tokens") or 0),
                    "ttft_ms": float(msg.get("ttft_ms") or 0.0),
                    "tok_per_sec": float(msg.get("tok_per_sec") or 0.0),
                }
            if evt == "error":
                return {"ok": False, "label": model_label, "error": str(msg.get("error") or "gen_error")}
        return {"ok": False, "label": model_label, "error": "arena_gen_timeout"}
    finally:
        SkynetSeedTrainerClientV1._shutdown_proc(proc, cmd="park", timeout_s=2.5)


def compare_seed_checkpoints_v1(
    profile_path: Path,
    target_a_id: str,
    target_b_id: str,
    question: str,
    *,
    voice_gender: str = "f",
    assets_root: Path | None = None,
) -> dict[str, object]:
    """Compare two checkpoints (`A` vs `B`) side-by-side on `question` and park back to `0.0 MiB VRAM`."""
    q_clean = " ".join(str(question or "").strip().split())
    if not q_clean:
        return {"ok": False, "error": "empty_question"}
    targets = {str(t["target_id"]): t for t in list_arena_checkpoint_targets(profile_path)}
    ta = targets.get(str(target_a_id))
    tb = targets.get(str(target_b_id))
    if ta is None or tb is None:
        return {"ok": False, "error": "checkpoint_target_not_found"}

    park_all_active_seed_trainers_sync()

    res_a = _run_single_arena_probe(
        seed_dir=Path(str(ta["seed_dir"])),
        weights_path=Path(str(ta["weights_path"])),
        model_label=str(ta["label"]),
        question=q_clean,
        voice_gender=voice_gender,
        assets_root=assets_root,
    )
    res_b = _run_single_arena_probe(
        seed_dir=Path(str(tb["seed_dir"])),
        weights_path=Path(str(tb["weights_path"])),
        model_label=str(tb["label"]),
        question=q_clean,
        voice_gender=voice_gender,
        assets_root=assets_root,
    )

    for tag_side, r_side in (("A", res_a), ("B", res_b)):
        if r_side.get("ok"):
            record_seed_training_log(
                profile_path,
                "[SEED · АРЕНА]",
                f"slot={tag_side} model=«{r_side.get('label')}» "
                f"predicted_intent={r_side.get('predicted_intent') or 'none'} "
                f"ttft_ms={float(r_side.get('ttft_ms') or 0.0):.1f} "
                f"tok_per_sec={float(r_side.get('tok_per_sec') or 0.0):.1f} "
                f"calc_used={bool(r_side.get('calc_used', False))}",
            )

    return {
        "ok": bool(res_a.get("ok") and res_b.get("ok")),
        "question": q_clean,
        "a": res_a,
        "b": res_b,
        "error": str(res_a.get("error") or res_b.get("error") or ""),
    }


# ---------------------------------------------------------------------------
# Cold `Skynet-Seed` Trainer Client (`SkynetVSEngine.exe --role core`)
# ---------------------------------------------------------------------------

class SkynetSeedTrainerClientV1:
    """Supervises the cold `Skynet-Seed` trainer daemon (`SkynetVSEngine.exe --role core`)."""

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
        """Train fresh BPE `tokenizer.json` (default `8192`) and initialize random `SkynetSeedTransformerV1` (`Step 0`)."""
        prep = prepare_seed_nursery_files(
            self.profile_path,
            model_id=self.model_id,
            vocab_size=vocab_size,
            retrain_tokenizer=True,
        )
        if not self.ensure_started(timeout_s=timeout_s):
            err = str(self._ready_info.get("error") or "seed_daemon_start_failed")
            record_seed_training_log(self.profile_path, "[SEED · ОШИБКА]", f"init_from_scratch failed: {err}")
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
                out = {
                    "ok": True,
                    "vocab_size": prep["vocab_size"],
                    "actual_vocab_size": prep["actual_vocab_size"],
                    "chars_per_token": prep["chars_per_token"],
                    "pid": self.pid,
                    "worker_pid": self.worker_pid,
                    "hosted_by_engine_exe": self.hosted_by_engine_exe,
                    **msg,
                }
                record_seed_training_log(
                    self.profile_path,
                    "[SEED · РОЖДЕНИЕ]",
                    f"model={self.model_id} vocab_size={out.get('vocab_size')} "
                    f"params={out.get('params_count')} train_loss={float(out.get('loss_initial') or 0.0):.4f} "
                    f"val_loss={float(out.get('val_loss_initial') or 0.0):.4f} "
                    f"lessons={out.get('lessons_count')} device={out.get('device')} "
                    f"vram_mib={out.get('vram_mib')}",
                )
                return out
            err_s = str(msg.get("error") or msg.get("event") or "init_failed")
            record_seed_training_log(self.profile_path, "[SEED · ОШИБКА]", f"init_from_scratch error={err_s}")
            return {"ok": False, "error": err_s}
        except queue.Empty:
            return {"ok": False, "error": "init_timeout"}
        finally:
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def train_steps(
        self,
        *,
        steps: int = SEED_STEP_INCREMENT,
        batch_size: int = 24,
        lr: float = 6e-4,
        diary_milestones: list[int] | None = None,
        temp_override_c: float | None = None,
        on_progress: Callable[[dict], None] | None = None,
        timeout_s: float = 300.0,
    ) -> dict[str, object]:
        """Run `steps` real AdamW gradient steps with `Val-Loss Auto-Stop` & `seed_training_*.log` audit."""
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
        last_logged_step = -1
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
                    p_step = int(msg.get("step") or 0)
                    if p_step - last_logged_step >= 75 or msg.get("auto_stopped_overfit_guard"):
                        last_logged_step = p_step
                        record_seed_training_log(
                            self.profile_path,
                            "[SEED · ПРОГРЕСС]",
                            f"step={p_step} train_loss={float(msg.get('loss') or 0.0):.4f} "
                            f"val_loss={float(msg.get('val_loss') or 0.0):.4f} "
                            f"lr={msg.get('lr', lr)} gpu_temp_c={msg.get('gpu_temp_c')} "
                            f"thermostat_cooling={bool(msg.get('thermostat_cooling'))} "
                            f"auto_stopped_overfit_guard={bool(msg.get('auto_stopped_overfit_guard'))}",
                        )
                    if on_progress is not None:
                        on_progress(msg)
                elif evt in ("train_done", "train_paused"):
                    out = {
                        "ok": True,
                        "pid": self.pid,
                        "worker_pid": self.worker_pid,
                        "hosted_by_engine_exe": self.hosted_by_engine_exe,
                        **msg,
                    }
                    tag = (
                        "[SEED · АВТО-СТОП]"
                        if out.get("auto_stopped_overfit_guard")
                        else ("[SEED · ПАУЗА]" if out.get("paused") else "[SEED · ОБУЧЕНИЕ]")
                    )
                    record_seed_training_log(
                        self.profile_path,
                        tag,
                        f"step={out.get('step')} steps_done={out.get('steps_done')} "
                        f"train_loss={float(out.get('loss_current') or 0.0):.4f} "
                        f"val_loss={float(out.get('val_loss_current') or 0.0):.4f} "
                        f"lr={out.get('lr', lr)} gpu_temp_c={out.get('gpu_temp_c')} "
                        f"thermostat_pauses={out.get('thermostat_pauses', 0)} "
                        f"auto_stopped_overfit_guard={bool(out.get('auto_stopped_overfit_guard'))} "
                        f"elapsed_ms={out.get('elapsed_ms')}",
                    )
                    return out
                elif evt in ("error", "eof"):
                    err_s = str(msg.get("error") or evt)
                    record_seed_training_log(self.profile_path, "[SEED · ОШИБКА]", f"train_steps error={err_s}")
                    return {"ok": False, "error": err_s}
        finally:
            with self._lock:
                self._training_active = False
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def pause_async(self) -> bool:
        """Non-blocking instant `< 100 ms` batch pause signal."""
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
        """Freeze an immutable versioned release `skynet-seed-v0.1-stepNNNN-<sha12>/`."""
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
                "size_mib": _compute_dir_size_mib(dest_dir),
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
        frozen_man["pinned"] = bool(frozen_man.get("pinned", False))
        frozen_man["frozen_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        _atomic_write_bytes(
            dest_dir / "seed_manifest.json",
            (json.dumps(frozen_man, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        sz_mib = _compute_dir_size_mib(dest_dir)
        record_seed_training_log(
            self.profile_path,
            "[SEED · ЧЕКПОИНТ]",
            f"action=frozen checkpoint_id={ckpt_id} step={step} "
            f"train_loss={float(mdoc.get('loss_current') or 0.0):.4f} "
            f"val_loss={float(mdoc.get('val_loss_current') or 0.0):.4f} size_mib={sz_mib}",
        )
        return {
            "ok": True,
            "already_existed": False,
            "checkpoint_id": ckpt_id,
            "path": str(dest_dir),
            "step": step,
            "weights_sha256": full_sha,
            "size_mib": sz_mib,
        }

    def read_nursery_state(self) -> dict[str, object]:
        """Read R42 nursery status (`seed_manifest.json`, `val_loss`, `growth_diary.json`, lessons, frozen checkpoints & GPU)."""
        sdir = self.seed_dir
        man_p = sdir / "seed_manifest.json"
        diary_p = sdir / "growth_diary.json"
        tok_p = sdir / "tokenizer.json"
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
        cfg_d = mdoc.get("config") if isinstance(mdoc.get("config"), dict) else {}
        vocab_sz = int(mdoc.get("vocab_size") or cfg_d.get("vocab_size") or 0)
        if vocab_sz <= 0 and tok_p.is_file():
            try:
                vocab_sz = int(json.loads(tok_p.read_text(encoding="utf-8")).get("vocab_size") or 0)
            except Exception:
                vocab_sz = 0
        if vocab_sz <= 0:
            vocab_sz = DEFAULT_STAGE0_VOCAB_SIZE

        diary_entries: list[dict] = []
        if diary_p.is_file():
            try:
                raw_d = json.loads(diary_p.read_text(encoding="utf-8"))
                if isinstance(raw_d, list):
                    diary_entries = raw_d
            except Exception:
                diary_entries = []

        raw_overfit = bool(mdoc.get("auto_stopped_overfit_guard", False))
        overfit_active = bool(
            initialized
            and raw_overfit
            and int(mdoc.get("lessons_count") or 0) == (base_cnt + teacher_cnt)
        )

        return {
            "initialized": initialized,
            "seed_dir": str(sdir),
            "nursery_root": str(sdir.parent),
            "id": str(mdoc.get("id") or self.model_id),
            "display_name": str(mdoc.get("display_name") or "Skynet-Seed v0.1"),
            "badge_label": str(mdoc.get("badge_label") or "Skynet-Seed v0.1 · Своя сеть"),
            "architecture": str(mdoc.get("architecture") or "SkynetSeedTransformerV1 · RoPE-GQA-SwiGLU"),
            "params_count": int(mdoc.get("params_count") or 0),
            "vocab_size": vocab_sz,
            "step": int(mdoc.get("step") or 0),
            "tokens_seen": int(mdoc.get("tokens_seen") or 0),
            "loss_initial": float(mdoc.get("loss_initial") or 0.0),
            "loss_current": float(mdoc.get("loss_current") or 0.0),
            "val_loss_initial": float(mdoc.get("val_loss_initial") or 0.0),
            "val_loss_current": float(mdoc.get("val_loss_current") or 0.0),
            "auto_stopped_overfit_guard": overfit_active,
            "trained_dual_gender": bool(mdoc.get("trained_dual_gender", False)),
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
    """Synchronously park all running Seed trainers to `0.0 MiB VRAM`."""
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
