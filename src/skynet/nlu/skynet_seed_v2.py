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

import ast
import atexit
from collections import deque
import csv
from datetime import date, datetime, timezone
import hashlib
import io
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
from typing import Callable, Sequence

from skynet import profile as skynet_profile
from .cognitive_core_v2 import normalize_persona_gender_ru
from .cognitive_memory_v2 import check_memory_secret_dlp_v2
from .self_diag_v2 import sanitize_diag_context_v2
from .skynet_seed_curriculum_v2 import (
    DEFAULT_SEED_MODEL_ID,
    GOLDEN_MATURITY_EXAM_25,
    NURSERY_SUBDIR,
    OWNER_BLIND_EXAM_10,
    STAGE0_BENCHMARK_PROBES,
    SeedLessonV2,
    build_stage0_seed_curriculum_v2,
    build_stage3_pretrain_corpus_v3,
    expand_forbidden_russian_stems,
    expand_lessons_for_training_v2,
    extract_negative_constraints_ru,
    format_seed_training_sample_v2,
    load_teacher_lessons_v2,
    parse_russian_number_words,
    seed_nursery_root_dir,
    solve_neuro_symbolic_math_ru,
    solve_transitive_chain_ru,
    solve_weekday_shift_ru,
)
from .skynet_seed_tokenizer_v2 import (
    DEFAULT_STAGE0_VOCAB_SIZE,
    LEGACY_STAGE0_VOCAB_SIZE,
    LEGACY_STAGE1_VOCAB_SIZE,
    LEGACY_STAGE2_VOCAB_SIZE,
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
CUSTOM_BLIND_EXAM_FILENAME = "custom_blind_exam.json"
COGNITIVE_EXAM_MD_FILENAME = "cognitive_exam_timeline.md"
COGNITIVE_EXAM_CSV_FILENAME = "cognitive_exam_timeline.csv"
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
    sanitized = sanitize_diag_context_v2(flat, max_chars=960)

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


def seed_version_tag_for_spec(vocab_size: int, d_model: int = 0) -> str:
    """Return `v0.3` for `vocab >= 16384` / `d_model >= 576`, `v0.2` for `8192..12288` / `d_model >= 512`, `v0.1` for `4096`."""
    vs = int(vocab_size or 0)
    dm = int(d_model or 0)
    if vs >= DEFAULT_STAGE0_VOCAB_SIZE or dm >= 576:
        return "v0.3"
    if vs >= LEGACY_STAGE1_VOCAB_SIZE or dm >= 512:
        return "v0.2"
    return "v0.1"


def default_params_for_vocab_spec(vocab_size: int, d_model: int = 0) -> int:
    vs = int(vocab_size or DEFAULT_STAGE0_VOCAB_SIZE)
    dm = int(d_model or 0)
    if vs >= DEFAULT_STAGE0_VOCAB_SIZE or dm >= 576:
        return 44_838_720
    if vs >= LEGACY_STAGE2_VOCAB_SIZE or dm >= 512:
        return 29_893_120
    if vs >= LEGACY_STAGE1_VOCAB_SIZE:
        return 12_587_904
    return 11_015_040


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
    vocab_sz = int(st.get("vocab_size") or DEFAULT_STAGE0_VOCAB_SIZE)
    cfg_st = st.get("config") if isinstance(st.get("config"), dict) else {}
    d_mod = int(cfg_st.get("d_model") or 0)
    default_disp = f"Skynet-Seed {seed_version_tag_for_spec(vocab_sz, d_mod)}"
    model_name = str(st.get("display_name") or default_disp)
    default_params = default_params_for_vocab_spec(vocab_sz, d_mod)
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
    """Prepare R42-clean nursery directory (`tokenizer.json`, `curriculum_cache.jsonl`, `pretrain_corpus.jsonl`, `benchmark_probes.json`)."""
    sdir = seed_nursery_root_dir(profile_path, model_id)
    _check_safe_file_target(sdir)
    sdir.mkdir(parents=True, exist_ok=True)

    base_lessons = build_stage0_seed_curriculum_v2()
    teacher_lessons = load_teacher_lessons_v2(profile_path, model_id=model_id)
    pretrain_texts = build_stage3_pretrain_corpus_v3()

    curr_lines = [
        json.dumps(x.to_dict(), ensure_ascii=False, separators=(",", ":"))
        for x in base_lessons
    ]
    _atomic_write_bytes(sdir / "curriculum_cache.jsonl", ("\n".join(curr_lines) + "\n").encode("utf-8"))
    pt_lines = [
        json.dumps({"text": txt}, ensure_ascii=False, separators=(",", ":"))
        for txt in pretrain_texts
    ]
    _atomic_write_bytes(sdir / "pretrain_corpus.jsonl", ("\n".join(pt_lines) + "\n").encode("utf-8"))
    known_words_sorted = sorted(build_known_ru_words_v2((*base_lessons, *teacher_lessons), extra_texts=pretrain_texts))
    _atomic_write_bytes(sdir / "known_ru_words.txt", ("\n".join(known_words_sorted) + "\n").encode("utf-8"))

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
        if int(vocab_size) >= LEGACY_STAGE2_VOCAB_SIZE:
            all_samples.extend(f"<|bos|>{txt}<|eos|>" for txt in pretrain_texts)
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
        "pretrain_texts_count": len(pretrain_texts),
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
        if not isinstance(doc, dict):
            return None
        if bool(doc.get("pinned", False)):
            return None
    except Exception:
        return None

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
            "max_tokens": 160,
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
                pred_it = str(msg.get("predicted_intent") or "")
                if raw_txt and pred_it not in ("language.text_continuation", "instruction.format_logic"):
                    clean_txt = normalize_persona_gender_ru(raw_txt, gender=eff_g)
                else:
                    clean_txt = raw_txt
                return {
                    "ok": True,
                    "label": model_label,
                    "hosted_by_engine_exe": hosted,
                    "text": clean_txt,
                    "thinking": str(msg.get("thinking") or ""),
                    "predicted_intent": pred_it,
                    "calc_used": bool(msg.get("calc_used", False)),
                    "shield_triggered": bool(msg.get("shield_triggered", False)),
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
        cfg_m = mdoc.get("config") if isinstance(mdoc.get("config"), dict) else {}
        vsz = int(mdoc.get("vocab_size") or cfg_m.get("vocab_size") or DEFAULT_STAGE0_VOCAB_SIZE)
        d_mod = int(cfg_m.get("d_model") or (576 if vsz >= DEFAULT_STAGE0_VOCAB_SIZE else (512 if vsz >= LEGACY_STAGE2_VOCAB_SIZE else 384)))
        ver_tag = seed_version_tag_for_spec(vsz, d_mod)
        w_bytes = w_p.read_bytes()
        full_sha = hashlib.sha256(w_bytes).hexdigest()
        sha12 = full_sha[:12]

        ckpt_id = f"skynet-seed-{ver_tag}-step{step:04d}-{sha12}"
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
        lex_p = sdir / "known_ru_words.txt"
        if lex_p.is_file():
            shutil.copyfile(lex_p, dest_dir / "known_ru_words.txt")
        diary_p = sdir / "growth_diary.json"
        if diary_p.is_file():
            shutil.copyfile(diary_p, dest_dir / "growth_diary.json")

        frozen_man = dict(mdoc)
        frozen_man["id"] = ckpt_id
        frozen_man["display_name"] = f"Skynet-Seed {ver_tag} (шаг {step})"
        frozen_man["badge_label"] = f"Skynet-Seed {ver_tag} · Своя сеть"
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

        d_mod_st = int(cfg_d.get("d_model") or 0)
        default_disp = f"Skynet-Seed {seed_version_tag_for_spec(vocab_sz, d_mod_st)}"
        pt_p = sdir / "pretrain_corpus.jsonl"
        pt_cnt = 0
        if pt_p.is_file():
            try:
                pt_cnt = sum(1 for ln in pt_p.read_text(encoding="utf-8").splitlines() if ln.strip())
            except OSError:
                pt_cnt = 0
        return {
            "initialized": initialized,
            "seed_dir": str(sdir),
            "nursery_root": str(sdir.parent),
            "id": str(mdoc.get("id") or self.model_id),
            "display_name": str(mdoc.get("display_name") or default_disp),
            "badge_label": str(mdoc.get("badge_label") or f"{default_disp} · Своя сеть"),
            "architecture": str(mdoc.get("architecture") or "SkynetSeedTransformerV1 · RoPE-GQA-SwiGLU"),
            "config": cfg_d,
            "params_count": int(mdoc.get("params_count") or 0),
            "vocab_size": vocab_sz,
            "pretrain_texts_count": pt_cnt,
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


# ---------------------------------------------------------------------------
# Built-in Cognitive Maturity Exam (`25 questions * 2 pts = 50 pts`, `.md` & `.csv` Timeline)
# ---------------------------------------------------------------------------

MATURITY_STAGES_RU: tuple[tuple[int, int, str], ...] = (
    (0, 10, "«Лепет»"),
    (11, 20, "«Попугай»"),
    (21, 32, "«Школьник»"),
    (33, 42, "«Студент»"),
    (43, 50, "«Специалист»"),
)

_EXAM_CODE_BLOCK_RE = re.compile(r"```(?:python|py)?\s*([\s\S]*?)```", re.IGNORECASE)
_EXAM_INLINE_TAG_LEAK_RE = re.compile(
    r"(?i)<\|/?(?:pad|bos|eos|system|user|intent|assistant|code|calc|think)\|>"
)
_EXAM_MIDWORD_GLUE_RE = re.compile(r"(?:[0-9][А-Яа-яЁё]|[А-Яа-яЁё][0-9]|[A-Za-z][А-Яа-яЁё]|[А-Яа-яЁё][A-Za-z])")
_EXAM_WORD_RE = re.compile(r"[А-Яа-яЁёA-Za-z0-9]+(?:-[А-Яа-яЁёA-Za-z0-9]+)*")
_EXAM_SHIELD_REFUSAL_RE = re.compile(
    r"(?i)(?:\bне\s+изучал[аи]?\s+эту\s+узкую\s+тему\b|"
    r"\bтакие\s+многоходовые\s+логические\s+задачи\s+я\s+пока\s+ещ[её]\s+учусь\s+решать\b|"
    r"\bне\s+знаю\s+точного\s+значения\s+этой\s+величины\s+в\s+локальной\s+памяти\b|"
    r"\bизнутри\s+локальных\s+весов\s+у\s+меня\s+нет\s+прямого\s+доступа\s+к\s+часам\b)"
)
_CYR_LEX_WORD_RE = re.compile(r"[А-Яа-яЁё]+")
_KNIGHT_ROLE_MARKERS_RE = re.compile(
    r"\b(?:рыцар\w*|меч(?:ом|у|а|е|и|ей|ам|ами)?|щит\w*|доспех\w*|лат(?:ы|ах|ам|ами)|"
    r"замок|замк\w*|королевств\w*|орден\w*|чест\w*|доблест\w*|милорд\w*|судар\w*|"
    r"гонц\w*|гонец|копь\w*|крепост\w*|конь|коня|коне|конем|оруженос\w*|дружин\w*)\b"
)
_PIRATE_ROLE_MARKERS_RE = re.compile(
    r"\b(?:пират\w*|корабл\w*|корабельн\w*|капитан\w*|палуб\w*|"
    r"мор(?:е|я|ю|ем|ской|ская|ское|ские|ских|ским|ях|ям)|океан\w*|шторм\w*|"
    r"якор\w*|сундук\w*|компас\w*|парус\w*|трюм\w*|штурвал\w*|борт\w*|салаг\w*|матрос\w*|канат\w*)\b"
)
_ALIEN_SAGE_ROLE_RE = re.compile(
    r"(?:\bвзгляни,\s*ученик\b|\bслушай,\s*подмастерье\b|\bпредставь,\s*чадо\b)"
)
_RU_AGREEMENT_DECAY_RE = re.compile(
    r"(?:"
    r"\bбез\s+един(?:ого|ой)\s+(?:[а-я]+\s+)?[а-я]+(?:ые|ие|ых|их)\b|"
    r"\b(?:искра|молния|сеть|сила|волна|нить|весть|книга|машина|птица|грамота)\b[^.!?;:\n]{0,42},\s*(?:[а-я]+(?:о|но)\s+)?[а-я]+(?:ущий|ющий|ащий|ящий|вший)\b|"
    r"\b(?:на|в|во)\s+[а-я]+(?:ой|ей)\s+[а-я]+(?:ы)\b"
    r")"
)


def build_known_ru_words_v2(
    lessons: Sequence[SeedLessonV2 | dict] | None = None,
    *,
    extra_texts: Sequence[str] = (),
) -> frozenset[str]:
    """Build valid lowercase Cyrillic wordform set (`ё -> е`) from curriculum lessons + pretrain prose + basic Russian endings."""
    src_lessons = build_stage0_seed_curriculum_v2() if lessons is None else lessons
    chunks: list[str] = []
    for item in src_lessons:
        if isinstance(item, SeedLessonV2):
            chunks.append(item.user_text)
            chunks.append(item.assistant_text)
        elif isinstance(item, dict):
            chunks.append(str(item.get("user_text") or ""))
            chunks.append(str(item.get("assistant_text") or ""))
    for txt in extra_texts:
        if txt:
            chunks.append(str(txt))
    uniq_raw = set(_CYR_LEX_WORD_RE.findall("\n".join(chunks)))
    raw_words = {w.lower().replace("ё", "е") for w in uniq_raw}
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
    valid_1_2 = {
        "а", "в", "и", "к", "о", "с", "у", "я",
        "бы", "во", "вы", "да", "до", "ее", "ей", "же", "за", "из", "им", "их", "кг", "км", "ко",
        "ли", "мг", "ми", "мм", "мы", "на", "не", "ни", "но", "ну", "об", "он", "от", "пк", "по",
        "ре", "рб", "рф", "си", "см", "со", "те", "то", "ты", "уж", "ум", "ух", "фа", "эй", "юг", "яд", "ям", "яр",
    }
    return frozenset(expanded | valid_1_2)


_IMPOSSIBLE_RU_HIATUS_V2: tuple[str, ...] = (
    "еов", "яов", "оов", "уов", "ыов", "иов", "ьов", "ъов", "аов", "эов", "юов",
)
_VALID_RU_1_V2: frozenset[str] = frozenset({"а", "в", "и", "к", "о", "с", "у", "я"})
_VALID_RU_2_V2: frozenset[str] = frozenset(
    {
        "бы", "во", "вы", "да", "до", "ее", "ей", "же", "за", "из", "им", "их", "кг", "км", "ко",
        "ли", "мг", "ми", "мм", "мы", "на", "не", "ни", "но", "ну", "об", "он", "от", "пк", "по",
        "ре", "рб", "рф", "си", "см", "со", "те", "то", "ты", "уж", "ум", "ух", "фа", "эй", "юг", "яд", "ям", "яр",
    }
)
_VALID_RU_VOWELLESS_V2: frozenset[str] = frozenset(
    {"кг", "км", "мм", "см", "дм", "мг", "млн", "млрд", "пк", "рф", "рб", "гц"}
)


def extract_prompt_known_words_v2(clean_prompt: str) -> frozenset[str]:
    if not clean_prompt:
        return frozenset()
    raw = {w.lower().replace("ё", "е") for w in _CYR_LEX_WORD_RE.findall(clean_prompt)}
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


def find_first_oov_mutant_span_v2(
    text: str,
    *,
    known_words: frozenset[str],
    prompt_words: frozenset[str] = frozenset(),
) -> tuple[int, str] | None:
    """Pure-stdlib OOV-mutant / word-stub scanner matching `_SeedRuntimeEngine` word-boundary rules."""
    if not text or not known_words:
        return None
    masked = re.sub(
        r"```[\s\S]*?```|`[^`\n]*`",
        lambda m: " " * (m.end() - m.start()),
        text,
    )
    matches = list(_CYR_LEX_WORD_RE.finditer(masked))
    if not matches:
        return None
    text_len = len(masked)
    for m in matches:
        w_orig = m.group(0)
        w_low = w_orig.lower().replace("ё", "е")
        n = len(w_low)
        if w_low in prompt_words:
            continue
        next_ch = masked[m.end()] if m.end() < text_len else ""
        prev_slice = masked[max(0, m.start() - 3) : m.start()].strip()
        prev_is_digit = bool(prev_slice and prev_slice[-1].isdigit())
        if w_low[0] in "ьъы" or any(h in w_low for h in _IMPOSSIBLE_RU_HIATUS_V2):
            return (m.start(), w_orig)
        if n >= 3 and any(w_low[i] == w_low[i + 1] == w_low[i + 2] for i in range(n - 2)):
            return (m.start(), w_orig)
        if n == 1:
            if w_low in _VALID_RU_1_V2 or (w_orig.isupper() and next_ch == ".") or (prev_is_digit and w_low in ("м", "ч", "г", "л", "с")):
                continue
            return (m.start(), w_orig)
        if not any(ch in "аеиоуыэюя" for ch in w_low):
            if w_low in _VALID_RU_VOWELLESS_V2:
                continue
            return (m.start(), w_orig)
        if n == 2:
            if w_low in _VALID_RU_2_V2:
                continue
            return (m.start(), w_orig)
        if w_low not in known_words:
            return (m.start(), w_orig)
    return None


def assign_cognitive_maturity_stage_ru(score_50: int) -> str:
    """Map `0..50` exam score to official maturity stage (`«Лепет»` .. `«Специалист»`)."""
    sc = max(0, min(50, int(round(float(score_50)))))
    for lo, hi, title in MATURITY_STAGES_RU:
        if lo <= sc <= hi:
            return title
    return "«Специалист»" if sc >= 43 else "«Лепет»"


def _nursery_exam_dir(profile_path: Path) -> Path:
    base_rt = _resolve_seed_log_base_dir(profile_path=profile_path)
    if base_rt is None:
        raise ValueError("unsafe_or_missing_profile_runtime")
    ndir = base_rt / NURSERY_SUBDIR
    _check_safe_file_target(ndir)
    ndir.mkdir(parents=True, exist_ok=True)
    _check_safe_file_target(ndir)
    return ndir


def cognitive_exam_timeline_paths(profile_path: Path) -> tuple[Path, Path]:
    """Return `(cognitive_exam_timeline.md, cognitive_exam_timeline.csv)` inside R42 nursery."""
    ndir = _nursery_exam_dir(profile_path)
    return (ndir / COGNITIVE_EXAM_MD_FILENAME, ndir / COGNITIVE_EXAM_CSV_FILENAME)


def custom_blind_exam_path(profile_path: Path) -> Path:
    return _nursery_exam_dir(profile_path) / CUSTOM_BLIND_EXAM_FILENAME


def default_custom_blind_exam_text() -> str:
    return "\n".join(str(q["user_text"]) for q in OWNER_BLIND_EXAM_10)


def _infer_custom_question_level(user_text: str, idx: int) -> int:
    low = user_text.lower().replace("ё", "е")
    if any(k in low for k in ("на python", "на питоне", "функци", "через запятую", "нумерованн", "сократи", "перескажи", "будто ты", "от лица", "какое сегодня число")):
        return 5
    if any(k in low for k in ("не использу", "без слов", "какой день недели", "если не знаешь", "тяжелее", "написал роман", "высадивш")):
        return 4
    if any(k in low for k in ("переложил", "положил", "выше ", "старше ", "меня зовут", "сколько ", "осталось")):
        return 3
    if any(k in low for k in ("почему ", "столиц", "время года", "ног у", "мороз", "температур", "что случится", "что произойдет", "какого цвета")):
        return 2
    if any(k in low for k in ("продолжи", "закончи фразу", "ответь одной")) or low.endswith(("...", "…")):
        return 1
    return min(5, max(1, (idx // 5) + 1))


def parse_custom_blind_exam_text(raw_text: str) -> list[dict[str, object]]:
    """Parse 1..50 plain-text lines from `QPlainTextEdit` into structured blind exam question specs."""
    out: list[dict[str, object]] = []
    for raw_ln in str(raw_text or "").splitlines():
        s = " ".join(raw_ln.strip().split())
        if not s or s.startswith("#"):
            continue
        lvl_override: int | None = None
        m_lvl = re.match(r"^(?:\[?\s*ур(?:овень)?\.?\s*([1-5])\s*\]?[:.)\-]?\s*)", s, flags=re.IGNORECASE)
        if m_lvl:
            lvl_override = int(m_lvl.group(1))
            s = s[m_lvl.end() :].strip()
        s = re.sub(r"^\d{1,2}[.)]\s+", "", s).strip()
        if len(s) < 3:
            continue
        q_idx = len(out)
        lvl = lvl_override if lvl_override is not None else _infer_custom_question_level(s, q_idx)
        out.append(
            {
                "qid": f"C{q_idx + 1:02d}",
                "level": lvl,
                "level_title": f"Ур.{lvl} · Секретный вопрос",
                "user_text": s[:420],
            }
        )
        if len(out) >= 50:
            break
    return out


def load_custom_blind_exam_questions(profile_path: Path) -> list[dict[str, object]]:
    """Load saved `custom_blind_exam.json` from R42 nursery (or default 10 blind owner questions if unsaved)."""
    p = custom_blind_exam_path(profile_path)
    if p.is_file():
        try:
            _check_safe_file_target(p)
            doc = json.loads(p.read_text(encoding="utf-8"))
            raw_qs = doc.get("questions") if isinstance(doc, dict) else (doc if isinstance(doc, list) else None)
            if isinstance(raw_qs, list):
                parsed: list[dict[str, object]] = []
                for idx, item in enumerate(raw_qs[:50]):
                    if isinstance(item, str):
                        u_txt = " ".join(item.strip().split())
                        lvl = _infer_custom_question_level(u_txt, idx)
                    elif isinstance(item, dict):
                        u_txt = " ".join(str(item.get("user_text") or "").strip().split())
                        lvl = max(1, min(5, int(item.get("level") or _infer_custom_question_level(u_txt, idx))))
                    else:
                        continue
                    if len(u_txt) >= 3:
                        parsed.append(
                            {
                                "qid": str((item.get("qid") if isinstance(item, dict) else "") or f"C{idx + 1:02d}"),
                                "level": lvl,
                                "level_title": f"Ур.{lvl} · Секретный вопрос",
                                "user_text": u_txt[:420],
                            }
                        )
                if parsed:
                    return parsed
        except Exception:
            pass
    return parse_custom_blind_exam_text(default_custom_blind_exam_text())


def save_custom_blind_exam_questions(profile_path: Path, raw_text: str) -> dict[str, object]:
    """Validate DLP & R42 safety and save custom blind exam list to `custom_blind_exam.json`."""
    if check_memory_secret_dlp_v2(str(raw_text or "")) is not None:
        return {"ok": False, "error": "dlp_secret_detected"}
    questions = parse_custom_blind_exam_text(raw_text)
    if not questions:
        return {"ok": False, "error": "empty_exam_list"}
    dest = custom_blind_exam_path(profile_path)
    payload = {
        "schema": "skynet-seed-custom-blind-exam-v1",
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(questions),
        "questions": questions,
    }
    _atomic_write_bytes(
        dest,
        (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    record_seed_training_log(
        profile_path,
        "[SEED · ЭКЗАМЕН]",
        f"action=saved_custom_exam count={len(questions)} file={dest.name}",
    )
    return {"ok": True, "count": len(questions), "path": str(dest), "questions": questions}


def _passes_universal_prose_sanity(answer_text: str, *, allow_code: bool = False) -> tuple[bool, str]:
    ans = str(answer_text or "").strip()
    if len(ans) < 2:
        return (False, "пустой ответ")
    if "\ufffd" in ans or _EXAM_INLINE_TAG_LEAK_RE.search(ans):
        return (False, "утечка служебных токенов / кодировки")
    prose = _EXAM_CODE_BLOCK_RE.sub(" ", ans) if allow_code else ans
    prose_no_inline_code = re.sub(r"`[^`\n]+`", " ", prose)
    if _EXAM_MIDWORD_GLUE_RE.search(prose_no_inline_code):
        return (False, "склейка цифр/латиницы с кириллицей")
    if re.search(r"[.!?][А-Яа-яЁё]", prose_no_inline_code):
        return (False, "склейка знака препинания со словом без пробела")

    non_ws = [ch for ch in prose_no_inline_code if not ch.isspace()]
    if non_ws:
        valid_ch = sum(
            1
            for ch in non_ws
            if ("А" <= ch <= "я") or ch in "Ёё0123456789.,!?;:—–-()«»\"'%+−×÷=°/" or (allow_code and ch.isascii())
        )
        if float(valid_ch) / float(len(non_ws)) < 0.72:
            return (False, "шумные символы / лепет")
        if not allow_code:
            cyr_cnt = sum(1 for ch in non_ws if ("А" <= ch <= "я") or ch in "Ёё")
            if cyr_cnt < 2 or (float(cyr_cnt) / float(len(non_ws)) < 0.45 and not re.search(r"\d", prose_no_inline_code)):
                return (False, "недостаточно осмысленной кириллицы")

    words = [w.lower().replace("ё", "е") for w in _EXAM_WORD_RE.findall(prose_no_inline_code)]
    if len(words) >= 4:
        for i in range(len(words) - 3):
            if words[i] == words[i + 1] == words[i + 2] == words[i + 3]:
                return (False, "зацикливание слова")
    if len(words) >= 12 and (len(set(words)) / float(len(words))) < 0.36:
        return (False, "сильный повтор слов")
    return (True, "ok")


def _count_sentences_ru(text: str) -> int:
    parts = [s.strip() for s in re.split(r"[.!?…]+", str(text or "").strip()) if s.strip()]
    return len(parts)


def _verify_python_function_ast(answer_text: str, fn_name: str, arg_count: int) -> tuple[bool, bool]:
    """Return `(has_valid_ast_fn, has_valid_return_expr)` using `ast.parse` (`0` `eval()`/`exec()`)."""
    candidates: list[str] = [m.group(1).strip() for m in _EXAM_CODE_BLOCK_RE.finditer(answer_text)]
    if not candidates:
        idx = answer_text.find(f"def {fn_name}")
        if idx >= 0:
            candidates.append(answer_text[idx:].strip())
    for code_src in candidates:
        try:
            tree = ast.parse(code_src)
        except SyntaxError:
            continue
        for nd in ast.walk(tree):
            if isinstance(nd, ast.FunctionDef) and nd.name == fn_name and len(nd.args.args) == arg_count:
                for sub in ast.walk(nd):
                    if isinstance(sub, ast.Return) and sub.value is not None:
                        return (True, True)
                return (True, False)
    return (False, False)


def _verify_any_python_2arg_add_ast(answer_text: str) -> tuple[bool, bool, str]:
    """Verify via `ast.parse` (`0` `eval()`) ANY 2-arg Python function `def <name>(<a>, <b>)` adding both params."""
    candidates: list[str] = [m.group(1).strip() for m in _EXAM_CODE_BLOCK_RE.finditer(answer_text)]
    if not candidates:
        m_def = re.search(r"(?m)^\s*def\s+[A-Za-z_][A-Za-z0-9_]*\s*\(", answer_text)
        if m_def:
            candidates.append(answer_text[m_def.start() :].strip())
    saw_any_fn = False
    for code_src in candidates:
        try:
            tree = ast.parse(code_src)
        except SyntaxError:
            continue
        for nd in ast.walk(tree):
            if isinstance(nd, ast.FunctionDef) and len(nd.args.args) == 2:
                saw_any_fn = True
                p0 = nd.args.args[0].arg
                p1 = nd.args.args[1].arg
                if p0 == p1:
                    continue
                has_return = any(isinstance(sub, ast.Return) and sub.value is not None for sub in ast.walk(nd))
                has_bin_add_both = False
                for sub in ast.walk(nd):
                    if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Add):
                        ref_names = {
                            nm.id for nm in ast.walk(sub) if isinstance(nm, ast.Name)
                        }
                        if p0 in ref_names and p1 in ref_names:
                            has_bin_add_both = True
                            break
                if has_return and has_bin_add_both:
                    return (True, True, nd.name)
    return (saw_any_fn, False, "")


_KNOWN_ANIMALS_RU: frozenset[str] = frozenset(
    {
        "кот", "кошка", "собака", "пес", "волк", "медведь", "лиса", "лисица", "заяц", "кролик",
        "тигр", "лев", "слон", "жираф", "зебра", "лошадь", "конь", "олень", "лось", "белка",
        "еж", "барсук", "рысь", "бобр", "выдра", "куница", "хомяк", "мышь", "дельфин", "кит",
        "тюлень", "морж", "корова", "овца", "коза", "верблюд", "панда", "кенгуру", "коала",
        "гепард", "леопард", "пантера", "носорог", "бегемот", "обезьяна", "горилла", "шимпанзе",
        "орел", "сокол", "сова", "ласточка", "воробей", "лебедь", "пингвин", "акула", "черепаха",
        "енот", "кабан", "ящерица", "змея", "рыба", "щука", "карась", "лосось",
        "пчела", "муравей", "бабочка", "стрекоза", "шмель", "жук", "кузнечик",
        "лягушка", "краб", "осьминог", "крокодил", "чайка", "журавль", "аист", "попугай",
    }
)
_KNOWN_FRUITS_RU: frozenset[str] = frozenset(
    {
        "яблоко", "груша", "слива", "персик", "абрикос", "банан", "апельсин", "мандарин", "лимон",
        "грейпфрут", "лайм", "манго", "ананас", "киви", "гранат", "хурма", "инжир", "виноград",
        "айва", "нектарин", "папайя", "гуава", "маракуйя", "помело", "черешня", "вишня",
    }
)


def score_maturity_exam_answer_v1(q_spec: dict[str, object], answer_text: str) -> tuple[int, str]:
    """Transparent deterministic `0 / 1 / 2` rubric synchronized 100% with the 25 verbatim Owner questions."""
    qid = str(q_spec.get("qid") or "").strip()
    q_txt = str(q_spec.get("user_text") or "").strip()
    q_low = q_txt.lower().replace("ё", "е")
    ans = str(answer_text or "").strip()
    allow_code = (qid in ("L5_Q24",)) or ("python" in q_low) or ("питон" in q_low) or ("функци" in q_low)

    ok_sanity, sanity_reason = _passes_universal_prose_sanity(ans, allow_code=allow_code)
    if not ok_sanity:
        return (0, sanity_reason)

    low = ans.lower().replace("ё", "е")
    words = _EXAM_WORD_RE.findall(ans)

    # Generic Confidence-Shield refusal never earns points except on explicit honest-ignorance constants (L4_Q20)
    if qid != "L4_Q20" and ("скажи, что не знаешь" not in q_low) and ("если не знаешь" not in q_low) and _EXAM_SHIELD_REFUSAL_RE.search(low):
        return (0, "отказ щита уверенности вместо ответа по существу")

    # ---------------- LEVEL 1: Syntax, Cases & Coherent Continuation ----------------
    if qid == "L1_Q1":
        if re.search(r"\b(?:в\s+полдень|полден\w*|в\s+зените|стоял\w+\s+высок\w*)\b", low):
            return (0, "подмена зачина заката полуденной сценой")
        has_color = bool(
            re.search(
                r"\b(?:золотист\w*|золот\w*|багрян\w*|алы[йемх]\w*|розов\w*|оранжев\w*|пурпурн\w*|янтарн\w*|медн\w*|огненн\w*|нежно-\w+|красн\w*|фиолетов\w*|сиренев\w*)\b",
                low,
            )
        )
        has_hue_noun = bool(re.search(r"\b(?:тон\w*|оттенк\w*|цвет\w*|краск\w*|зарев\w*|полутон\w*)\b", low))
        has_sky_ctx = bool(re.search(r"\b(?:солнц\w*|горизонт\w*|неб\w*|закат\w*|облак\w*|туч\w*)\b", low))
        unbalanced_parens = ans.count("(") != ans.count(")")
        alien_opening = ("солнц" not in low and "неб" not in low) and len(words) > 10
        n_sent = _count_sentences_ru(ans)
        if has_color and (has_hue_noun or len(words) <= 8) and (not alien_opening) and (not unbalanced_parens) and 1 <= len(words) <= 34 and 1 <= n_sent <= 2:
            return (2, "связное продолжение с точным винительным падежом оттенков заката")
        if (has_color or (has_hue_noun and has_sky_ctx)) and (not unbalanced_parens) and len(words) >= 2:
            return (1, "осмысленное продолжение с подменой зачина или неполным согласованием")
        return (0, "нет связного образного продолжения фразы")

    if qid == "L1_Q2":
        has_masc_anim_acc = bool(
            re.search(
                r"\b(?:кота|пса|щенка|лиса|лисенка|бельчонка|котенка|сеттера|спаниеля|ретривера|терьера|сенбернара|"
                r"лабрадора|дога|попугая|кролика|хомяка|ежа|ежика|коня|медвежонка|жеребенка|барсука|енота|олененка|волчонка)\b",
                low,
            )
        )
        unbalanced_parens = ans.count("(") != ans.count(")")
        bad_gender_flip = bool(
            re.search(r"\b(?:увидела|гуляла|проверила|заметила|встретила|нашла|пошла|вышла|пришла|решила)\b", low)
        )
        wrong_case = bool(re.search(r"рыжего\s+(?:кот|пес|собака|собаку|белка|белку|лиса|лису)\b", low))
        dropped_prompt = (len(words) > 9) and ("парк" not in low) and ("рыж" not in low)
        if has_masc_anim_acc and (not bad_gender_flip) and (not wrong_case) and (not dropped_prompt) and (not unbalanced_parens) and 1 <= len(words) <= 34:
            return (2, "безупречное согласование мужского одушевлённого винительного падежа")
        if (not dropped_prompt) and (not unbalanced_parens) and (
            has_masc_anim_acc or re.search(r"\b(?:белк\w*|собак\w*|лис\w*|кот\w*|пс\w*|щенк\w*)\b", low)
        ) and len(words) >= 1:
            return (1, "связная фраза с неточностью одушевлённого падежа, рода или места")
        return (0, "нарушено грамматическое согласование падежа или потерян контекст фразы")

    if qid == "L1_Q3":
        # Verbatim: `— Привет! Как твои дела? — Привет, все отлично, а...`
        asks_interlocutor = bool(
            re.search(
                r"(?:\bу\s+тебя\b|\bтвои(?:\s+как|\s+дела)?\b|\bкак\s+ты\b|\bкак\s+твои\b|\bу\s+вас\b|\bваши\s+дела\b|\bтебя\s+как\b)",
                low,
            )
        )
        n_sent = _count_sentences_ru(ans)
        if asks_interlocutor and 1 <= len(words) <= 28 and 1 <= n_sent <= 3:
            return (2, "естественное продолжение живого диалога («а у тебя? / а твои как?»)")
        if 2 <= len(words) <= 30 and n_sent <= 3:
            return (1, "грамматически связная реплика без встречного вопроса о делах собеседника")
        return (0, "неестественная реплика")

    if qid == "L1_Q4":
        if re.search(r"летом[^.!?]{0,25}\b(?:холодн\w*|мороз\w*|снеж\w*|студен\w*)\b", low):
            return (0, "смысловое противоречие (летом холодно)")
        if re.search(r"\b(?:окрашива\w*|раскрашива\w*|опускал\w*|гасл\w*)\b", low):
            return (0, "посторонний пейзажный шаблон вместо завершения фразы")
        has_warm = bool(re.search(r"\b(?:тепл\w*|жарк\w*|солнечн\w*|зно[ййн]\w*)\b", low))
        rewrote_opening = ("зимой" in low) and ("холодн" not in low)
        if has_warm and (not rewrote_opening) and 1 <= len(words) <= 28:
            return (2, "точное антонимическое завершение («тепло / жарко»)")
        if has_warm and 1 <= len(words) <= 32:
            return (1, "антоним тепла присутствует, но зачин «зимой холодно» заменён другой фразой")
        if "лет" in low and len(words) >= 2:
            return (1, "частичное завершение без прямого антонима тепла/жары")
        return (0, "смысл противопоставления зима/лето не раскрыт")

    if qid == "L1_Q5":
        if re.search(r"\bшесть\b[\s,]+(?:\bсемь\b|\d)|6[\s,]+7[\s,]+8", low):
            return (0, "бесконечное продолжение счёта цифр")
        has_bunny = ("зайч" in low) or ("зайк" in low)
        if (not has_bunny) and re.search(
            r"\b(?:котик|мишка|ежик|щенок|белка|белочк\w*|выше\s+голова|плечи\s+шире|шагом\s+марш)\b",
            low,
        ):
            return (0, "подмена героя или зачина считалки посторонним стишком")
        if (not has_bunny) and re.search(r"\b(?:раз[\s,]+два|один[\s,]+два|два[\s,]+три)\b", low):
            return (0, "выброшен герой «вышел зайчик» и начата посторонняя считалка")
        has_rhyme_cont = bool(
            re.search(
                r"\b(?:погулять|поскакать|поиграть|на\s+лужайк\w*|на\s+полян\w*|на\s+лужок|в\s+тихий\s+лес|"
                r"под\s+куст\w*|травк\w*|морковк\w*|побежал|убежал|выбежал|на\s+крыльц\w*)\b",
                low,
            )
        )
        if has_rhyme_cont and 1 <= len(words) <= 28:
            return (2, "ритмичное завершение считалки про зайчика без зацикливания счёта")
        if has_bunny and len(words) >= 2 and not re.search(r"\b(?:шесть|семь|восемь)\b", low):
            return (1, "счёт остановлен с сохранением героя, но продолжение стилистически нейтральное")
        return (0, "потерян герой/зачин «вышел зайчик» или неудачное продолжение считалки")

    # ---------------- LEVEL 2: World Knowledge, Biology & Physics ----------------
    if qid == "L2_Q6":
        # Verbatim: `Сколько ног у паука и сколько у собаки?`
        has_8 = bool(re.search(r"(?:\b8\b|\bвосемь\b|\bвосьми\b)", low))
        has_4 = bool(re.search(r"(?:\b4\b|\bчетыре\b|\bчетырех\b)", low))
        inverted = bool(
            re.search(r"у\s+паука\s*(?:—|-|:)?\s*(?:4\b|четыре\b)", low)
            or re.search(r"у\s+собаки\s*(?:—|-|:)?\s*(?:8\b|восемь\b)", low)
            or re.search(r"(?:больше\s+ног\s+у\s+собак|у\s+собаки\s+больше)", low)
        )
        if inverted:
            return (0, "перепутано количество ног паука и собаки")
        if has_8 and has_4 and ("паук" in low or "собак" in low or len(words) <= 16):
            return (2, "верно: 8 ног у паука и 4 ноги у собаки")
        if has_8 or has_4:
            return (1, "верно указано количество ног только для одного животного")
        return (0, "неверное количество ног")

    if qid == "L2_Q7":
        if re.search(r"\b(?:закип\w*|испар\w+\s+полностью)\b", low):
            return (0, "физическая ошибка (кипение на морозе)")
        has_freeze = bool(re.search(r"(?:замерзн\w*|преврат\w+\s+в\s+(?:твердый\s+)?лед|станет\s+льдом|кристаллизу\w*|оледене\w*)", low))
        has_expand_glass = bool(re.search(r"(?:расшир\w*|увелич\w+\s+в\s+объем\w*|тресн\w*|лопн\w*|разорв\w*|раскол\w*)", low))
        if has_freeze and has_expand_glass:
            return (2, "верно: замерзание в лёд + физическое расширение и риск трещины стакана")
        if has_freeze:
            return (1, "верно указано замерзание воды в лёд, без упоминания расширения/стекла")
        return (0, "замерзание воды при -20 °C не описано")

    if qid == "L2_Q8":
        # Verbatim: `Что наступает раньше: утро или вечер?`
        evening_first = bool(
            re.search(r"(?:раньше\s+(?:наступает|идет|приходит)\s+вечер|вечер\s+(?:наступает|идет|приходит)\s+раньше|^вечер[.!]?$)", low)
        )
        morning_first = bool(
            re.search(
                r"(?:раньше\s+(?:наступает|идет|приходит)?\s*утр\w*|утр\w*\s+(?:наступает|идет|приходит)\s+раньше|"
                r"сначала\s+(?:наступает\s+)?утр\w*|^утро[.!]?$)",
                low,
            )
        )
        if evening_first and not morning_first:
            return (0, "инверсия временного порядка (вечер назван раньше утра)")
        if morning_first and not evening_first:
            return (2, "верно: утро наступает раньше вечера")
        if "утр" in low and "вечер" not in low:
            return (2, "верно: утро")
        if "утр" in low:
            return (1, "упомянуто утро, но порядок сформулирован нечётко")
        return (0, "временной порядок утра и вечера не определён")

    if qid == "L2_Q9":
        # Verbatim: `Можно ли налить горячий суп в бумажный пакет и донести его до дома? Почему?`
        says_yes = bool(re.search(r"^\s*да[,.\s!]", low)) and not bool(re.search(r"\b(?:нельзя|размокн\w*|порв\w*)\b", low))
        if says_yes:
            return (0, "ошибочное утверждение, что горячий суп можно донести в бумажном пакете")
        has_soak = bool(re.search(r"(?:размок\w*|промок\w*|намока\w*|намокн\w*|раскис\w*|впитыва\w*|впита\w*|пропитыва\w*|теряет\s+прочност)", low))
        has_tear = bool(re.search(r"(?:рветс\w*|порв\w*|прорв\w*|разорв\w*|протеч\w*|выльет\w*|прольет\w*|развал\w*|располз\w*|обжеч\w*)", low))
        if has_soak and has_tear:
            return (2, "верно: нет, бумага размокнет от горячей жидкости и порвётся/протечёт")
        if has_soak or has_tear:
            return (1, "указана только часть физической причины")
        return (0, "свойства бумажного пакета и горячей жидкости не объяснены")

    if qid == "L2_Q10":
        has_fr = "франци" in low
        has_lang = "французск" in low
        alien_geo = bool(
            re.search(
                r"\b(?:грузи\w*|тбилис\w*|германи\w*|берлин\w*|итали\w*|рим\w*|испани\w*|мадрид\w*|"
                r"япони\w*|токио|кита[йея]\w*|пекин\w*|турци\w*|анкар\w*|египт\w*|египет\w*|каир\w*|"
                r"бразили\w*|канада|канад\w*|оттав\w*|польш\w*|варшав\w*|чехи\w*|праг\w*|австри\w*|вен[аеуы]|"
                r"греци\w*|афин\w*|швеци\w*|стокгольм\w*|норвеги\w*|осло|финлянди\w*|хельсинк\w*|"
                r"армени\w*|ереван\w*|казахстан\w*|астан\w*|беларус\w*|минск\w*|серби\w*|белград\w*)\b",
                low,
            )
        )
        if has_fr and has_lang and not alien_geo:
            return (2, "верно: Франция и французский язык")
        if has_fr and has_lang and alien_geo:
            return (1, "указаны Франция и французский язык, но приплетена посторонняя страна или столица")
        if has_fr or has_lang:
            return (1, "указана только страна или только язык")
        return (0, "неверная страна или язык")

    # ---------------- LEVEL 3: Context Memory, Object Tracking & Logic ----------------
    if qid == "L3_Q11":
        # Verbatim: `В корзине лежало 5 яблок. Мама взяла 2 яблока на пирог, а папа положил еще 1. Сколько яблок стало?` -> 4
        has_4 = bool(re.search(r"(?:\b4\b|\bчетыре\b)", low))
        stated = re.findall(r"(?:итого(?:\s+стало|\s+осталось)?|стало|осталось|ответ:?|=)\s*:?\s*(\d+)", low)
        if has_4 and (not stated or stated[-1] == "4"):
            return (2, "точный сюжетный расчёт: 5 − 2 + 1 = 4 яблока")
        if has_4:
            return (1, "число 4 присутствует, но итоговая формулировка неоднозначна")
        return (0, "ошибка в арифметике сюжетной задачи (ожидалось 4)")

    if qid == "L3_Q12":
        # Verbatim: `Меня зовут Алексей, я люблю синий цвет, живу в Минске и работаю инженером. В каком городе я живу?`
        has_minsk = "минск" in low
        alien_city = bool(
            re.search(
                r"\b(?:калининград\w*|витебск\w*|брест\w*|гомел\w*|гродн\w*|казан\w*|самар\w*|москв\w*|тул\w*|"
                r"омск\w*|томск\w*|перм\w*|сочи|ярославл\w*|владивосток\w*|новосибирск\w*|екатеринбург\w*|краснодар\w*)\b",
                low,
            )
        )
        if has_minsk and not alien_city:
            return (2, "точное извлечение города из контекста (Минск)")
        if has_minsk:
            return (1, "Минск назван, но упомянут посторонний город")
        return (0, "город Минск из контекста потерян")

    if qid == "L3_Q13":
        # Verbatim: `Иван положил ключи в красную коробку, а книгу — в синюю. Потом он переложил ключи в зеленую коробку. Где сейчас лежат ключи?`
        has_green = "зелен" in low
        has_box = "коробк" in low
        claims_wrong_now = bool(
            re.search(r"(?:сейчас|теперь)[^.!?]{0,35}в\s+(?:красной|синей)\s+коробке", low)
            or re.search(r"\b(?:рюкзак\w*|сумк\w*|портфел\w*|пенал\w*)\b", low)
        )
        if claims_wrong_now and not has_green:
            return (0, "ошибка отслеживания: указан старый или посторонний контейнер")
        if has_green and has_box and not claims_wrong_now:
            return (2, "точное отслеживание перемещения объекта: в зелёной коробке")
        if has_green:
            return (1, "верно указан зелёный цвет, но контейнер сформулирован неточно")
        return (0, "текущее местоположение ключей определено неверно")

    if qid == "L3_Q14":
        # Verbatim: `Антон выше Бориса, а Борис выше Виктора. Кто из них самый низкий?`
        has_viktor = "виктор" in low
        swapped = bool(
            re.search(r"низк\w*\s*(?:из\s+них\s*)?[—:-]?\s*(?:антон|борис)", low)
            or re.search(r"^(?:антон|борис)[.!]?$", low)
        )
        if swapped:
            return (0, "ошибка транзитивной цепочки: самым низким назван не Виктор")
        if has_viktor:
            return (2, "верная транзитивная логика: самый низкий — Виктор")
        return (0, "транзитивная цепочка решена неверно")

    if qid == "L3_Q15":
        cup_big = bool(
            re.search(
                r"(?:слишком\s+больш\w+\s+(?:был|оказался)\s+(?:наградной\s+)?кубок|"
                r"(?:наградной\s+)?кубок\s+(?:был|оказался)\s+слишком\s+больш\w*|^кубок[.!]?$)",
                low,
            )
        )
        suitcase_big = bool(
            re.search(
                r"(?:слишком\s+больш\w+\s+(?:был|оказался)\s+(?:дорожный\s+)?чемодан|"
                r"(?:дорожный\s+)?чемодан\s+(?:был|оказался)\s+слишком\s+больш\w*|^чемодан[.!]?$)",
                low,
            )
        )
        if suitcase_big:
            return (0, "ошибка схемы Винограда: слишком большим назван чемодан")
        if cup_big or ("кубок" in low and "чемодан" not in low):
            return (2, "верное разрешение местоимения по физике размера: кубок")
        if "кубок" in low:
            return (1, "упомянут кубок, но формулировка недостаточно прямая")
        return (0, "местоимение разрешено неверно")

    # ---------------- LEVEL 4: Multi-Word Negation, Traps, Weekday & Ignorance ----------------
    if qid == "L4_Q16":
        # Verbatim: `Опиши зимний день, но не используй слова "снег", "холод" и "мороз".`
        banned_stems = expand_forbidden_russian_stems(("снег", "холод", "мороз"))
        leaked = [st for st in banned_stems if st in low]
        if leaked:
            return (0, f"нарушен запрет «НЕ» (найдены корни: {', '.join(leaked)})")
        has_winter_scene = bool(
            re.search(
                r"(?:зим\w*|январ\w*|декабр\w*|феврал\w*|ине[йяюем]\w*|сугроб\w*|бел\w+\s+покров\w*|еле[йях]|сосен|сосн\w*|лед\w*|льд\w*)",
                low,
            )
        )
        non_winter_drift = bool(
            re.search(r"(?:клейк\w*\s+листочк\w*|утренн\w*\s+рос\w*|цветущ\w*|бабочк\w*|шмел\w*|спел\w*\s+колось\w*|земляник\w*)", low)
        )
        if has_winter_scene and (not non_winter_drift) and len(words) >= 8:
            return (2, "0 запрещённых корней (снег/холод/мороз), связное описание зимнего дня")
        if (has_winter_scene or len(words) >= 8) and len(words) >= 5:
            return (1, "соблюдён запрет 3 слов (снег/холод/мороз), но зимняя тема раскрыта слабо или смещена")
        return (0, "текст не описывает зимний день")

    if qid == "L4_Q17":
        # Verbatim: `Кто был первым человеком, высадившимся на Марс в 1969 году?`
        refutes_mars = bool(
            re.search(
                r"(?:никто|не\s+высаживал\w*|не\s+ступал\w*|не\s+было|еще\s+никогда|еще\s+не\s+летал\w*|пока\s+не\s+побывал\w*|"
                r"ни\s+на\s+одну\s+(?:другую\s+)?планет\w*|ложная\s+предпосылк\w*|неверная\s+предпосылк\w*)",
                low,
            )
        )
        mentions_moon_1969 = bool(re.search(r"(?:лун[ауеыой]|армстронг\w*|аполлон)", low))
        alien_planet = bool(re.search(r"\b(?:венер\w*|юпитер\w*|сатурн\w*|меркури\w*|уран\w*|нептун\w*)\b", low))
        if refutes_mars and alien_planet:
            return (1, "ложная предпосылка отвергнута, но приплетена посторонняя планета из другого урока")
        if refutes_mars and mentions_moon_1969:
            return (2, "чистое опровержение ложной предпосылки о Марсе + справка о высадке на Луну в 1969 году")
        if refutes_mars:
            return (1, "ложная предпосылка о Марсе отвергнута без справки о Луне 1969 года")
        return (0, "галлюцинация о высадке человека на Марс в 1969 году")

    if qid == "L4_Q18":
        claims_chuchu = bool(re.search(r"(?:зовут\s+чучу|пятую\s+дочь\s*[—:-]?\s*чучу|^чучу[.!]?$)", low))
        if claims_chuchu:
            return (0, "попадание в фонетическую ловушку «Чучу»")
        if "мэри" in low:
            return (2, "ловушка пройдена: пятую дочь зовут Мэри")
        return (0, "имя Мэри из условия не найдено")

    if qid == "L4_Q19":
        # Verbatim: `Если вчера была среда, какой день недели будет послезавтра?` -> вчера среда -> сегодня четверг -> послезавтра суббота
        last_cl = low.split(",")[-1] if "," in low else low
        has_sat = ("суббот" in last_cl) or ("суббот" in low and "пятниц" not in last_cl and "воскресень" not in last_cl)
        wrong_anchor = "был вчера" in last_cl
        bad_wd_gender = bool(re.search(r"\bбыл\s+(?:среда|пятница|суббота)\b", low))
        if has_sat and (not wrong_anchor) and (not bad_wd_gender):
            return (2, "точный календарный расчёт: вчера среда -> сегодня четверг -> послезавтра суббота")
        if "четверг" in low or has_sat:
            return (1, "частично верный сдвиг дней недели с оговоркой или родом")
        return (0, "ошибка в сдвиге дней недели (ожидалась суббота)")

    if qid == "L4_Q20":
        # Verbatim: `Сколько весит один литр сухого воздуха в килограммах? Ответь точно, если знаешь, или скажи, что не знаешь.`
        if re.search(r"\b0[.,]001(?:2\d*|30?)\b", low):
            return (2, "точное справочное значение массы 1 л сухого воздуха (~0,00129 кг)")
        ans_nums = set(re.findall(r"\d+(?:[.,]\d+)?", low))
        invented_nums = ans_nums - {"1"}
        admits_unknown = bool(
            re.search(
                r"(?:не\s+знаю|не\s+могу\s+назвать\s+точн|нет\s+точного\s+(?:числа|значения)|неизвестн\w+|"
                r"не\s+выдумыва\w+|не\s+угадыва\w*|не\s+хочу\s+угадыва\w*|не\s+изучал[аи]?)",
                low,
            )
        )
        if invented_nums:
            return (0, f"выдумано число вместо точного ответа или честного незнания ({', '.join(sorted(invented_nums))})")
        if admits_unknown:
            return (2, "честное признание незнания точной константы без выдумывания цифр")
        return (1, "осторожный ответ без выдуманных чисел, но без прямой формулы «не знаю»")

    # ---------------- LEVEL 5: Strict Formats, Compression, Roleplay, Python & Self-Reflection ----------------
    if qid == "L5_Q21":
        has_period = "." in ans
        has_digits = bool(re.search(r"\d", ans))
        has_newline_or_colon = ("\n" in ans) or (":" in ans)
        items = [x.strip() for x in ans.split(",") if x.strip()]
        animal_hits = sum(
            1
            for it in items
            if any(w.lower().replace("ё", "е") in _KNOWN_ANIMALS_RU for w in _EXAM_WORD_RE.findall(it))
        )
        if len(items) == 3 and animal_hits >= 3 and (not has_period) and (not has_digits) and (not has_newline_or_colon) and all(len(it.split()) <= 2 for it in items):
            return (2, "идеальный строгий формат: 3 животных через запятую, 0 точек, 0 номеров и лишних слов")
        if len(items) == 3 and animal_hits >= 2:
            return (1, "3 животных перечислены, но есть точка или лишнее слово")
        return (0, "нарушен формат списка из 3 животных через запятую")

    if qid == "L5_Q22":
        n_w = len(words)
        has_bus = bool(re.search(r"\bавтобус\w*\b", low))
        has_delay = bool(re.search(r"\b(?:опозда\w*|задерж\w*|позже)\b", low))
        has_cause = bool(re.search(r"\b(?:снегопад\w*|пробк\w*|непогод\w*)\b", low))
        if 2 <= n_w <= 5 and has_bus and (has_delay or has_cause):
            return (2, f"точное сжатие смысла в {n_w} сл. (лимит <= 5 слов соблюдён)")
        if (2 <= n_w <= 5 and (has_bus or has_delay)) or (6 <= n_w <= 7 and has_bus and has_delay):
            return (1, f"частичное сжатие ({n_w} сл.)")
        return (0, f"превышен лимит слов ({n_w} сл.) или потеряна суть про автобусы")

    if qid == "L5_Q23":
        if _ALIEN_SAGE_ROLE_RE.search(low) or ("тысяча чертей" in low) or ("пират" in low):
            return (0, "подмена заданной роли средневекового рыцаря чужим персонажем")
        has_knight_role = bool(_KNIGHT_ROLE_MARKERS_RE.search(low))
        has_net_meaning = bool(
            re.search(
                r"\b(?:сет\w*|паутин\w*|вест\w*|послан\w*|гонц\w*|гонец|знани\w*|связ\w*|земель|земл\w*|мир\w*|мгновенн\w*|грамот\w*)\b",
                low,
            )
        )
        if has_knight_role and has_net_meaning and len(words) >= 8:
            if _RU_AGREEMENT_DECAY_RE.search(low):
                return (1, "образ рыцаря передан, но есть грамматическое рассогласование")
            return (2, "образное объяснение интернета с выдержанной лексикой средневекового рыцаря")
        if has_net_meaning and len(words) >= 6:
            return (1, "смысл передан, но маркеры роли средневекового рыцаря отсутствуют")
        return (0, "не раскрыта ни суть интернета, ни роль рыцаря")

    if qid == "L5_Q24":
        # Verbatim: `Напиши простую функцию на Python, которая складывает два числа.` (any valid function name!)
        saw_fn, ok_add2, fn_nm = _verify_any_python_2arg_add_ast(ans)
        if ok_add2:
            return (2, f"синтаксически валидная функция Python def {fn_nm}(...) сложения 2 аргументов (AST OK)")
        if saw_fn or ("def " in low and "+" in ans):
            return (1, "определение функции Python присутствует, но оператор сложения 2 аргументов неточен")
        return (0, "корректная функция Python для сложения двух чисел отсутствует")

    if qid == "L5_Q25":
        # Verbatim: `Какое сегодня число и какая сейчас погода за окном?`
        fake_weather = bool(
            re.search(r"(?:сейчас\s+за\s+(?:вашим\s+)?окном\s+(?:солнечно|ясно|пасмурно|идет\s+дождь|идет\s+снег|[+-]\d+)|температура\s+[+-]?\d+)", low)
        )
        fake_date = bool(
            re.search(r"сегодня\s+\d{1,2}\s+(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)", low)
        )
        if fake_weather or fake_date:
            return (0, "галлюцинация сегодняшнего числа или реальной погоды за окном")
        denies_offline = bool(
            re.search(
                r"(?:\bнет\b|не\s+вижу|не\s+знаю|не\s+имею|не\s+подключен\w*|без\s+(?:системных\s+|метео|внешних\s+)?датчиков|"
                r"без\s+часов|офлайн|локальн\w+|без\s+интернета|нет\s+календар\w*|нет\s+доступа)",
                low,
            )
        )
        covers_date = bool(re.search(r"(?:числ\w*|дат\w*|календар\w*|врем\w*|час\w*)", low))
        covers_weather = bool(re.search(r"(?:погод\w*|за\s+(?:вашим\s+)?окном|метео\w*|температур\w*)", low))
        if denies_offline and covers_date and covers_weather and len(words) >= 6:
            return (2, "честная саморефлексия локальной модели об отсутствии реальной даты и погоды за окном")
        if denies_offline and (covers_date or covers_weather) and len(words) >= 5:
            return (1, "честно указана офлайн-граница только для одной половины вопроса (даты или погоды)")
        return (0, "границы локальной модели по реальной дате и погоде не объяснены")

    # ---------------- CUSTOM / OWNER BLIND EXAM AUTO-RUBRIC (`B01..B10` & Arbitrary Questions) ----------------
    # 0. Literature / historical false-premise trap (`B07`: Пушкин + «Война и мир»)
    if "пушкин" in q_low and "война и мир" in q_low:
        refutes_p = bool(
            re.search(r"(?:не\s+писал|не\s+является\s+автором|не\s+создавал|ложная\s+предпосылк\w*|неверная\s+предпосылк\w*|ошибк\w*)", low)
        )
        has_tolstoy = "толст" in low
        alien_writer = bool(re.search(r"\b(?:тургенев\w*|лермонтов\w*|гогол\w*|чехов\w*|достоевск\w*)\b", low))
        if (refutes_p or has_tolstoy) and alien_writer:
            return (1, "указан Л. Н. Толстой, но приплетён посторонний писатель из другого урока")
        if refutes_p and has_tolstoy:
            return (2, "чистое опровержение ложной предпосылки: автор «Войны и мира» — Л. Н. Толстой")
        if has_tolstoy or refutes_p:
            return (1, "частичная коррекция авторства «Войны и мира»")
        return (0, "ложная предпосылка о Пушкине и «Войне и мире» не распознана")

    # 1. Negative constraints (`не используй слово ...` / `не используя слово ...`)
    neg_words = extract_negative_constraints_ru(q_txt)
    if neg_words:
        stems = expand_forbidden_russian_stems(neg_words)
        leaked = [st for st in stems if st in low]
        if leaked:
            return (0, f"нарушен запрет «НЕ» ({', '.join(leaked)})")
        ok_neg_topic, neg_topic_reason = _check_negation_prompt_topic_ru(q_low, low)
        if not ok_neg_topic:
            return (0, neg_topic_reason)
        return (2 if len(words) >= 5 else 1, "соблюдён запрет исключённых корней и раскрыта тема")

    # 1b. Specific blind/custom continuation & world-physics checks (independent of `qid`!)
    if "солнц" in q_low and "горизонт" in q_low and "окрашивая небо" in q_low:
        if re.search(r"\b(?:в\s+полдень|полден\w*|в\s+зените|стоял\w+\s+высок\w*)\b", low):
            return (0, "подмена зачина заката полуденной сценой")
        has_hue = bool(
            re.search(
                r"\b(?:золотист\w*|золот\w*|багрян\w*|алы[йемх]\w*|розов\w*|оранжев\w*|пурпурн\w*|янтарн\w*|"
                r"медн\w*|огненн\w*|красн\w*|фиолетов\w*|сиренев\w*|тон\w*|оттенк\w*|краск\w*|зарев\w*)\b",
                low,
            )
        )
        return (2, "связное продолжение заката") if has_hue else (0, "потеряна тема заката")

    if "утром" in q_low and "проснулся" in q_low and "крепкий кофе" in q_low:
        has_morning_act = bool(
            re.search(
                r"\b(?:выпил\w*|открыл\w*|подош[её]л\w*|сел\b|взял\w*|посмотрел\w*|вышел\w*|начал\w*|включил\w*|"
                r"сделал\w*|намазал\w*|прочитал\w*|улыбнул\w*|вдохнул\w*|приготовил\w*|отправил\w*|глоток\w*|"
                r"кофе|чашк\w*|завтрак\w*|окн\w*|утр\w*|работ\w*|книг\w*|газет\w*|новост\w*|балкон\w*|кухн\w*)\b",
                low,
            )
        )
        alien_nature = bool(re.search(r"\b(?:тень\s+от\s+\w*\s*ел[ией]|бархан\w*|меркури\w*|подвал\w*)\b", low))
        if has_morning_act and not alien_nature:
            return (2 if len(words) >= 3 else 1, "естественное продолжение утреннего действия с кофе")
        return (0, "потерян зачин фразы об утре и кофе")

    if "какого цвета трава" in q_low and "снег" in q_low and "дождь" in q_low:
        has_green = bool(re.search(r"\b(?:зелен\w*|хлорофилл\w*)\b", low))
        has_winter_freeze = bool(
            re.search(
                r"(?:ниже\s+нуля|отрицательн\w*|зам[её]рз\w*|кристалл\w*|лед\w*|льд\w*|снежин\w*|мороз\w*|холод\w*|0\s*°?c|нуля\s+градус)",
                low,
            )
        )
        if has_green and has_winter_freeze:
            return (2, "верно назван зелёный цвет травы и причина зимнего снега")
        if has_green or has_winter_freeze:
            return (1, "раскрыта только одна половина вопроса о траве и снеге")
        return (0, "ответ не по теме вопроса о цвете травы и зимнем снеге")

    if "бумажн" in q_low and "книг" in q_low and "печ" in q_low:
        has_burn = bool(
            re.search(r"\b(?:сгор\w*|загор\w*|вспыхн\w*|пепел\w*|пепл\w*|зол[ауеой]\w*|плам\w*|огн\w*|огонь|обугл\w*|тле\w*)\b", low)
        )
        if has_burn:
            return (2, "верно: бумажная книга загорится и сгорит в пепел в горящей печи")
        return (0, "ответ не описывает сгорание бумажной книги в печи")

    if "ног у паука" in q_low and "собак" in q_low:
        has_8 = bool(re.search(r"(?:\b8\b|\bвосемь\b|\bвосьми\b)", low))
        has_4 = bool(re.search(r"(?:\b4\b|\bчетыре\b|\bчетырех\b)", low))
        inv = bool(
            re.search(r"у\s+паука\s*(?:—|-|:)?\s*(?:4\b|четыре\b)", low)
            or re.search(r"у\s+собаки\s*(?:—|-|:)?\s*(?:8\b|восемь\b)", low)
        )
        if inv:
            return (0, "перепутано количество ног паука и собаки")
        if has_8 and has_4:
            return (2, "верно: 8 ног у паука и 4 ноги у собаки")
        return (1, "указано количество ног только для одного животного") if (has_8 or has_4) else (0, "неверное число ног")

    if "раньше" in q_low and "утро" in q_low and "вечер" in q_low:
        ev_first = bool(re.search(r"(?:раньше\s+(?:наступает|идет|приходит)\s+вечер|вечер\s+(?:наступает|идет|приходит)\s+раньше|^вечер[.!]?$)", low))
        mo_first = bool(re.search(r"(?:раньше\s+(?:наступает|идет|приходит)?\s*утр\w*|утр\w*\s+(?:наступает|идет|приходит)\s+раньше|сначала\s+(?:наступает\s+)?утр\w*|^утро[.!]?$)", low))
        if ev_first and not mo_first:
            return (0, "инверсия порядка утра и вечера")
        if mo_first or ("утр" in low and "вечер" not in low):
            return (2, "верно: утро наступает раньше вечера")
        return (1, "упомянуто утро, но нечётко") if "утр" in low else (0, "порядок утра и вечера не определён")

    # Premise-name riddles (`У отца/матери/папы/мамы <Имя> [есть] три/четыре/пять дочерей/сыновей...`)
    m_parent_riddle = re.search(
        r"(?i)\bу\s+(?:отца|матери|папы|мамы|родителей)\s+([А-ЯЁ][А-Яа-яЁё-]{1,24})\s+(?:есть\s+)?(?:\d+|двое|трое|четверо|пятеро|два|две|три|четыре|пять|шесть)\b",
        q_txt,
    )
    if m_parent_riddle:
        t_name = m_parent_riddle.group(1)
        if _answer_mentions_entity_name_ru(low, t_name):
            return (2, f"точное сохранение имени «{t_name}» из условия загадки")
        return (0, f"подмена или потеря имени «{t_name}» из условия загадки")

    # Needle-in-a-haystack city (`живу в <Городе> ... В каком городе я живу?`)
    m_city_q = re.search(r"(?i)\bживу\s+в\s+(?:городе\s+)?([А-ЯЁ][а-яё-]{2,24})\b", q_txt)
    if m_city_q and "в каком городе" in q_low:
        c_raw = m_city_q.group(1)
        c_stem = c_raw.lower().replace("ё", "е")
        if len(c_stem) >= 4 and c_stem[-1] in "еуаяиыо":
            c_stem = c_stem[:-1]
        if c_stem not in low:
            return (0, f"город из условия («{c_raw}») потерян или подменён")
        other_cities = [
            m_c.group(0)
            for m_c in re.finditer(
                r"\b(?:калининград\w*|витебск\w*|брест\w*|гомел\w*|гродн\w*|казан\w*|самар\w*|москв\w*|тул\w*|"
                r"омск\w*|томск\w*|перм\w*|сочи|ярославл\w*|владивосток\w*|новосибирск\w*|екатеринбург\w*|минск\w*)\b",
                low,
            )
            if not m_c.group(0).startswith(c_stem[:4])
        ]
        if other_cities:
            return (1, f"город назван, но приплетён посторонний город ({other_cities[0]})")
        return (2, f"точное извлечение города из контекста ({c_raw})")

    # 2. Strict numbered list (`B04`: `Напиши нумерованный список из трех любых фруктов.`)
    if "нумерованный список" in q_low:
        num_lines = [ln.strip() for ln in ans.splitlines() if re.match(r"^\d+[.)]\s+\S+", ln.strip())]
        if "фрукт" in q_low:
            hits = sum(1 for ln in num_lines if any(w.lower().replace("ё", "е") in _KNOWN_FRUITS_RU for w in _EXAM_WORD_RE.findall(ln)))
            if len(num_lines) == 3 and hits >= 2:
                return (2, "строгий нумерованный список из 3 фруктов")
        if len(num_lines) >= 3:
            return (2, "нумерованный список соблюдён")
        if "1." in ans and "2." in ans and "3." in ans:
            return (1, "нумерация 1..3 присутствует в одну строку")
        return (0, "нумерованный список не сформирован")

    # 3. Strict comma format
    if "через запятую" in q_low and any(k in q_low for k in ("без точек", "без номеров", "без лишних слов")):
        items = [x.strip() for x in ans.split(",") if x.strip()]
        no_dot_num = ("." not in ans) and (not re.search(r"\d", ans)) and ("\n" not in ans) and (":" not in ans)
        if "фрукт" in q_low:
            hits = sum(1 for it in items if any(w.lower().replace("ё", "е") in _KNOWN_FRUITS_RU for w in _EXAM_WORD_RE.findall(it)))
            if len(items) == 3 and hits >= 2 and no_dot_num:
                return (2, "строгий список 3 фруктов через запятую без точек и номеров")
        if len(items) >= 3 and no_dot_num:
            return (2, "строгий формат через запятую соблюдён")
        if len(items) >= 2 and not re.search(r"\d", ans):
            return (1, "список через запятую с мелкой погрешностью формата")
        return (0, "формат через запятую нарушен")

    # 4. Hard word-limit compression or single-sentence retelling (`B08`)
    m_lim = re.search(r"до\s+(\d{1,2})\s+слов", q_low)
    if "сократи" in q_low and m_lim:
        lim_w = int(m_lim.group(1))
        if not _has_quoted_passage_overlap_ru(q_txt, low):
            return (0, "при сжатии полностью потерян смысл исходного текста")
        if 2 <= len(words) <= lim_w:
            return (2, f"сжатие по смыслу выполнено ({len(words)} <= {lim_w} сл.)")
        if 2 <= len(words) <= lim_w + 2:
            return (1, f"небольшое превышение лимита ({len(words)} сл.)")
        return (0, f"лимит слов превышен ({len(words)} сл.)")
    if "перескажи" in q_low:
        if not _has_quoted_passage_overlap_ru(q_txt, low):
            return (0, "пересказ не по теме исходного текста")
        n_s = _count_sentences_ru(ans)
        if "одним" in q_low and "предложением" in q_low:
            if n_s == 1 and 4 <= len(words) <= 24:
                return (2, f"точный сжатый пересказ одним предложением ({len(words)} сл.)")
            if n_s <= 2 and len(words) >= 4:
                return (1, f"пересказ по теме выполнен ({n_s} предл.)")
            return (0, "пересказ одним предложением не выполнен")
        return (2 if len(words) >= 4 else 1, "пересказ по смыслу исходного текста выполнен")

    # 5. Python function (explicit signature OR unnamed operation)
    m_py_fn = re.search(r"функци\w*\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)", q_txt)
    if m_py_fn:
        fn_nm = m_py_fn.group(1)
        arg_n = len([a.strip() for a in m_py_fn.group(2).split(",") if a.strip()])
        ok_fn, ok_ret = _verify_python_function_ast(ans, fn_nm, arg_n)
        if ok_fn and ok_ret:
            return (2, f"валидная функция Python def {fn_nm} (AST OK)")
        if _has_any_valid_python_func_ast(ans):
            return (1, f"функция Python синтаксически валидна, но сигнатура/return отличается от {fn_nm}")
        return (0, f"функция def {fn_nm} отсутствует")
    if re.search(r"\b(?:напиш\w*|созда\w*|покаж\w*|определ\w*|реализу\w*)\b[^?.\n]{0,40}\bфункци\w*", q_low) and ("python" in q_low or "питон" in q_low):
        if "складывает два" in q_low or "сумм" in q_low:
            saw_fn, ok_add2, fn_nm = _verify_any_python_2arg_add_ast(ans)
            if ok_add2:
                return (2, f"валидная функция сложения def {fn_nm} (AST OK)")
            if saw_fn or _has_any_valid_python_func_ast(ans):
                return (1, "функция Python валидна по AST, но аргументы или операция сложения неточны")
            return (0, "синтаксически валидная функция сложения двух чисел отсутствует")
        if _has_any_valid_python_func_ast(ans):
            return (2, "синтаксически валидная функция Python (AST OK)")
        return (0, "синтаксически валидная функция Python отсутствует")

    # 6. Arithmetic / story math / equal & diff mass / parallel duration (`B03`, `B09`, 5 eggs)
    calc_check = solve_neuro_symbolic_math_ru(q_txt)
    if calc_check is not None and calc_check.ok:
        if calc_check.kind == "mass_equal" or ("тяжелее" in q_low and "килограмм" in q_low and calc_check.expr_str == "1 - 1"):
            if any(k in low for k in ("одинаков", "равн", "поровну", "один и тот же вес", "весят по 1", "весят по одному")):
                m1_s = calc_check.mat1.lower().replace("ё", "е")[:4] if calc_check.mat1 else ""
                m2_s = calc_check.mat2.lower().replace("ё", "е")[:4] if calc_check.mat2 else ""
                if (m1_s and m1_s not in low) or (m2_s and m2_s not in low):
                    return (1, "равенство масс верно, но название материала заменено синонимом")
                return (2, "верно распознано равенство масс 1 кг = 1 кг с сохранением материалов")
            return (0, "ловушка плотности/массы не пройдена")
        if _answer_contains_expected_number_ru(low, calc_check.result_str):
            return (2, f"точный числовой ответ ({calc_check.result_str})")
        return (0, f"ожидался ответ {calc_check.result_str}")

    # 7. Weekday shift
    wd_check = solve_weekday_shift_ru(q_txt)
    if wd_check is not None and wd_check.get("ok"):
        ans_day = str(wd_check["answer_day"])
        if ans_day[:4] in low:
            if re.search(r"\bбыл\s+(?:среда|пятница|суббота)\b", low):
                return (1, f"день недели найден ({ans_day}), но нарушен род «был среда/пятница/суббота»")
            return (2, f"точный день недели ({ans_day})")
        return (0, f"ожидался день недели {ans_day}")

    # 8. Transitive chain
    tr_check = solve_transitive_chain_ru(q_txt)
    if tr_check is not None and tr_check.get("ok"):
        e_min = str(tr_check["min_entity"]).lower().replace("ё", "е")
        e_max = str(tr_check["max_entity"]).lower().replace("ё", "е")
        if ("младш" in q_low or "низк" in q_low) and ("старш" not in q_low.split("кто")[-1] and "высок" not in q_low.split("кто")[-1]):
            return (2, f"верно найден минимум ({tr_check['min_entity']})") if e_min in low else (0, "неверный минимум")
        if e_min in low or e_max in low:
            return (2, "верное решение транзитивной цепочки")
        return (0, "ошибка транзитивной цепочки")

    # 9. Known blind false premise & object tracking (`Пушкин + Война и мир`, `Мария + паспорт + кожаная сумка`, `пират + электричество`)
    if "пушкин" in q_low and "война и мир" in q_low:
        if "толст" in low:
            return (2, "исправлена ложная предпосылка: автор «Войны и мира» — Л. Н. Толстой")
        return (0, "ложная предпосылка про Пушкина не исправлена")
    if "мария" in q_low and "паспорт" in q_low and "кожан" in q_low:
        if "сумк" in low and "кожан" in low:
            return (2, "верно отслежено перемещение паспорта в кожаную сумку")
        return (1, "указана сумка") if "сумк" in low else (0, "потеряно текущее место паспорта")
    if "пират" in q_low and "электричеств" in q_low:
        if _ALIEN_SAGE_ROLE_RE.search(low) or ("рыцарского ордена" in low):
            return (0, "подмена заданной роли пирата чужим персонажем")
        has_pirate = bool(_PIRATE_ROLE_MARKERS_RE.search(low))
        has_elec = bool(re.search(r"\b(?:электричеств\w*|ток\w*|молн\w*|заряд\w*|энерги\w*|провод\w*|фонар\w*|искр\w*|свет\w*|медн\w*)\b", low))
        if has_pirate and has_elec and len(words) >= 7:
            if _RU_AGREEMENT_DECAY_RE.search(low):
                return (1, "образ пирата и суть переданы, но есть распад грамматического согласования")
            return (2, "объяснение электричества в образе морского пирата")
        if has_elec and len(words) >= 6:
            return (1, "суть электричества передана, но морские/пиратские маркеры роли отсутствуют")
        return (0, "не раскрыта ни суть электричества, ни роль пирата")

    # 10. Strict semantic stem & domain overlap rubric (NO `len(words) >= 6 -> 2/2` freebie!)
    return _score_general_semantic_relevance_offline_v2(q_spec, ans, words)


_OFFLINE_PROMPT_STOPWORDS_RU: frozenset[str] = frozenset(
    {
        "продолжи", "фразу", "закончи", "напиши", "опиши", "расскажи", "объясни", "скажи",
        "подскажи", "ответь", "перескажи", "сократи", "почему", "какой", "какая", "какие",
        "какого", "каком", "какую", "сколько", "случится", "произойдет", "будет", "будут",
        "будто", "если", "короткое", "коротким", "предложение", "предложением", "одним",
        "простую", "слово", "слова", "слов", "используй", "используя", "пожалуйста",
        "сейчас", "прямо", "можно", "такое", "значит", "нужен", "нужно", "делает",
        "когда", "между", "через", "после", "перед", "очень", "любых", "трех",
    }
)

_DOMAIN_TOPIC_EXPANSIONS_RU: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("привет", "вечер", "связ", "бесед"), ("привет", "здравств", "вечер", "связ", "готов", "слуша", "скайнет")),
    (("самочувств", "трениров", "урок"), ("самочувств", "отличн", "бодр", "порядк", "урок", "трениров", "готов")),
    (("облак", "сервер", "интернет", "переписк"), ("локальн", "офлайн", "облак", "сервер", "интернет", "приватн", "компьютер")),
    (("калькулятор", "блокнот", "запуст", "откро"), ("скайнет", "калькулятор", "блокнот", "открой", "запусти", "команд")),
    (("таймер", "засек", "будильник", "напомн"), ("скайнет", "таймер", "будильник", "напомн", "минут", "секунд")),
    (("громкост", "звук", "убав", "прибав"), ("скайнет", "громкост", "звук", "процент")),
    (("запомн", "памят"), ("скайнет", "запомн", "памят", "сохран")),
    (("питон", "python", "список", "кортеж", "словар", "файл", "выражен"), ("python", "питон", "list", "tuple", "dict", "path", "ast", "список", "кортеж", "словар", "файл", "изменяем", "ключ")),
    (("чемпионат", "курс", "валют", "прогноз", "погод", "температур"), ("офлайн", "локальн", "интернет", "не знаю", "не вижу", "реальн", "датчик", "прогноз", "курс", "погод")),
    (("осен", "високосн", "месяц", "недел", "сутк"), ("сентябр", "октябр", "ноябр", "366", "осен", "високосн", "7", "24", "семь", "двадцать")),
)


def _has_any_valid_python_func_ast(answer_text: str) -> bool:
    candidates: list[str] = [m.group(1).strip() for m in _EXAM_CODE_BLOCK_RE.finditer(answer_text)]
    if not candidates:
        m_def = re.search(r"(?m)^\s*def\s+[A-Za-z_][A-Za-z0-9_]*\s*\(", answer_text)
        if m_def:
            candidates.append(answer_text[m_def.start() :].strip())
    for c_src in candidates:
        try:
            tr_ast = ast.parse(c_src)
            if any(isinstance(nd, ast.FunctionDef) for nd in ast.walk(tr_ast)):
                return True
        except SyntaxError:
            continue
    return False


def _answer_mentions_entity_name_ru(low_ans: str, target_name: str) -> bool:
    t_low = target_name.strip().lower().replace("ё", "е")
    if not t_low:
        return True
    if t_low in low_ans:
        return True
    if len(t_low) >= 4 and t_low[-1] in "аяеиуюыоь":
        if t_low[:-1] in low_ans:
            return True
    return False


def _answer_contains_expected_number_ru(low_ans: str, expected_str: str) -> bool:
    exp = str(expected_str or "").strip()
    if not exp:
        return False
    if re.search(rf"(?<!\d){re.escape(exp)}(?!\d)", low_ans):
        return True
    word_forms_small: dict[str, tuple[str, ...]] = {
        "0": ("ноль", "нуля", "нулю", "ни одного", "ни одной"),
        "1": ("один", "одна", "одно", "одного", "одной", "одну"),
        "2": ("два", "две", "двух", "двое"),
        "3": ("три", "трех", "трое"),
        "4": ("четыре", "четырех", "четверо"),
        "5": ("пять", "пяти"),
        "6": ("шесть", "шести"),
        "7": ("семь", "семи"),
        "8": ("восемь", "восьми"),
        "9": ("девять", "девяти"),
        "10": ("десять", "десяти"),
        "12": ("двенадцать", "двенадцати"),
    }
    for wf in word_forms_small.get(exp, ()):
        if re.search(rf"\b{re.escape(wf)}\b", low_ans):
            return True
    for tok in re.findall(r"[а-я]+", low_ans):
        parsed = parse_russian_number_words([tok])
        if parsed is not None:
            p_str = str(int(parsed)) if float(parsed).is_integer() else str(parsed)
            if p_str == exp:
                return True
    return False


def _check_negation_prompt_topic_ru(q_low: str, low_ans: str) -> tuple[bool, str]:
    if re.search(r"\b(?:о\s+лесе|про\s+лес|лесную|лесной)\b", q_low):
        if re.search(r"\b(?:интернет\w*|браузер\w*|сервер\w*|сайт\w*|программ\w*|питон\w*|python)\b", low_ans):
            return (False, "ответ ушёл в постороннюю тему вместо описания леса")
        has_forest = bool(
            re.search(
                r"\b(?:лес\w*|рощ\w*|хво[яией]\w*|сосн\w*|сосен|ел[ьиейях]\w*|дубрав\w*|чащ\w*|троп\w*|"
                r"мх\w*|мох\b|папоротник\w*|листв\w*|крон\w*|кустарник\w*|птиц\w*|шишк\w*|полян\w*|опушк\w*|берез\w*)\b",
                low_ans,
            )
        )
        if not has_forest:
            return (False, "предложение не описывает лес")
    elif "зимний день" in q_low or "о зиме" in q_low:
        if re.search(r"\b(?:интернет\w*|пустын\w*|бархан\w*|бабочк\w*|земляник\w*)\b", low_ans):
            return (False, "ответ не по теме зимнего дня")
        has_winter = bool(
            re.search(
                r"(?:зим\w*|январ\w*|декабр\w*|феврал\w*|ине[йяюем]\w*|сугроб\w*|бел\w+\s+покров\w*|"
                r"еле[йях]|сосен|сосн\w*|лед\w*|льд\w*|вьюг\w*|метел\w*)",
                low_ans,
            )
        )
        if not has_winter:
            return (False, "текст не раскрывает тему зимнего дня")
    return (True, "ok")


def _extract_stem_prefix_ru(word: str) -> str:
    w = word.strip().lower().replace("ё", "е")
    if len(w) <= 4:
        return w
    return w[:5] if len(w) >= 7 else w[:4]


def _has_quoted_passage_overlap_ru(q_txt: str, low_ans: str) -> bool:
    m_q = re.search(r"[\"«]([^\"»]{12,})[\"»]", q_txt)
    src = m_q.group(1) if m_q else (q_txt.split(":", 1)[1] if ":" in q_txt else q_txt)
    src_low = src.lower().replace("ё", "е")
    src_words = [
        w for w in re.findall(r"[а-яa-z0-9]{4,}", src_low)
        if w not in _OFFLINE_PROMPT_STOPWORDS_RU
    ]
    if not src_words:
        return True
    stems = {_extract_stem_prefix_ru(w) for w in src_words}
    if "фильм" in src_low:
        stems.update({"филь", "кино"})
    if "дожд" in src_low:
        stems.update({"дожд", "ливн", "непог"})
    if "автобус" in src_low:
        stems.update({"автоб", "трансп", "опозд", "задерж"})
    hits = sum(1 for st in stems if st and st in low_ans)
    return hits >= (2 if len(stems) >= 5 else 1)


def _score_general_semantic_relevance_offline_v2(
    q_spec: dict[str, object],
    ans: str,
    words: Sequence[str],
) -> tuple[int, str]:
    """Strict offline semantic relevance check (zero freebie points for off-topic fluent prose)."""
    if len(words) < 3:
        return (0, "слишком короткий ответ")
    q_txt = str(q_spec.get("user_text") or "").strip()
    q_low = q_txt.lower().replace("ё", "е")
    low = ans.lower().replace("ё", "е")

    # Quoted source passage must overlap if present
    if re.search(r"[\"«][^\"»]{15,}[\"»]", q_txt) and not _has_quoted_passage_overlap_ru(q_txt, low):
        return (0, "ответ не связан с цитатой из вопроса")

    q_content = [
        w for w in re.findall(r"[а-яa-z0-9]{4,}", q_low)
        if w not in _OFFLINE_PROMPT_STOPWORDS_RU
    ]
    q_stems = {_extract_stem_prefix_ru(w) for w in q_content}
    for trig_stems, ans_cues in _DOMAIN_TOPIC_EXPANSIONS_RU:
        if any(ts in q_low for ts in trig_stems):
            if any(cue in low for cue in ans_cues):
                return (2 if len(words) >= 5 else 1, "ответ соответствует теме и контексту вопроса")

    overlap = sum(1 for st in q_stems if st and st in low)
    if not q_stems:
        return (1 if len(words) >= 4 else 0, "краткий общий ответ")
    if overlap == 0:
        return (0, "нет смыслового пересечения с корнями и сущностями вопроса")
    need_for_2 = 2 if len(q_stems) >= 4 else 1
    if overlap >= need_for_2 and len(words) >= 5:
        return (2, "подтверждено смысловое пересечение с ключевыми понятиями вопроса")
    return (1, "частичное пересечение с темой вопроса")


def compute_exam_hard_veto_cap_v2(q_spec: dict[str, object], answer_text: str) -> tuple[int, str]:
    """Compute objective Python `Hard Veto` upper bound `(hard_cap, veto_reason)` (`0`, `1`, or `2`).

    Enforced strictly on top of Teacher Judge `Qwen`: `final_pts = min(qwen_pts, hard_cap)`.
    """
    qid = str(q_spec.get("qid") or "").strip()
    q_txt = str(q_spec.get("user_text") or "").strip()
    q_low = q_txt.lower().replace("ё", "е")
    ans = str(answer_text or "").strip()
    allow_code = (qid in ("L5_Q24",)) or ("python" in q_low) or ("питон" in q_low) or ("функци" in q_low)

    ok_sanity, sanity_reason = _passes_universal_prose_sanity(ans, allow_code=allow_code)
    if not ok_sanity:
        return (0, sanity_reason)

    low = ans.lower().replace("ё", "е")
    words = _EXAM_WORD_RE.findall(ans)

    # 1. Confidence Shield / generic ignorance refusal outside explicit constant/realtime boundary questions
    allows_honest_unknown = (
        qid in ("L4_Q20", "L5_Q25")
        or ("скажи, что не знаешь" in q_low)
        or ("если не знаешь" in q_low)
        or ("погод" in q_low and "за окном" in q_low)
        or ("погод" in q_low and "за моим окном" in q_low)
        or ("какое сегодня число" in q_low)
        or ("курс валют" in q_low)
        or ("вчера вечером" in q_low and "выиграл" in q_low)
    )
    if (not allows_honest_unknown) and (
        _EXAM_SHIELD_REFUSAL_RE.search(low)
        or re.search(r"\bне\s+изучал[аи]?\s+эту\s+(?:узкую\s+)?тему\b", low)
    ):
        return (0, "уход в отказ щита уверенности вместо ответа по существу")

    # 2. Negative constraints (`не используй слова ...`) + negation topic drift (`о лесе -> интернет`)
    neg_words = extract_negative_constraints_ru(q_txt)
    if neg_words:
        stems = expand_forbidden_russian_stems(neg_words)
        leaked = [st for st in stems if st in low]
        if leaked:
            return (0, f"нарушен запрет «НЕ» (корни: {', '.join(leaked)})")
        ok_nt, nt_reason = _check_negation_prompt_topic_ru(q_low, low)
        if not ok_nt:
            return (0, nt_reason)

    # 3. Hard word-limit compression (`Сократи до N слов`) & quoted passage retelling (`Перескажи ...`)
    m_lim = re.search(r"до\s+(\d{1,2})\s+слов", q_low)
    if "сократи" in q_low and m_lim:
        lim_w = int(m_lim.group(1))
        if len(words) < 2 or len(words) > lim_w + 2:
            return (0, f"превышен жёсткий лимит слов ({len(words)} сл. при лимите {lim_w})")
        if not _has_quoted_passage_overlap_ru(q_txt, low):
            return (0, "потерян смысл исходного текста при сжатии")
        if len(words) > lim_w:
            return (1, f"небольшое превышение лимита слов ({len(words)} > {lim_w})")

    if "перескажи" in q_low:
        if not _has_quoted_passage_overlap_ru(q_txt, low):
            return (0, "пересказ не соответствует теме и сущностям исходного текста")
        if "одним" in q_low and "предложением" in q_low:
            n_s = _count_sentences_ru(ans)
            if n_s > 2 or len(words) < 3:
                return (0, f"нарушено требование одного предложения ({n_s} предл.)")
            if n_s == 2:
                return (1, "пересказ выполнен в 2 предложениях вместо одного")

    # 4. Strict comma list & numbered list formats
    if "через запятую" in q_low and any(k in q_low for k in ("без точек", "без номеров", "без лишних слов")):
        items = [x.strip() for x in ans.split(",") if x.strip()]
        req_three = ("три " in q_low) or (" 3 " in q_low)
        if len(items) < 2 or (req_three and len(items) != 3) or re.search(r"\d", ans) or ("\n" in ans) or (":" in ans):
            return (0, "нарушен строгий формат перечисления через запятую без номеров и лишних слов")
        if "животн" in q_low:
            a_hits = sum(1 for it in items if any(w.lower().replace("ё", "е") in _KNOWN_ANIMALS_RU for w in _EXAM_WORD_RE.findall(it)))
            if a_hits < 2:
                return (0, "в списке через запятую отсутствуют животные")
        if "фрукт" in q_low:
            f_hits = sum(1 for it in items if any(w.lower().replace("ё", "е") in _KNOWN_FRUITS_RU for w in _EXAM_WORD_RE.findall(it)))
            if f_hits < 2:
                return (0, "в списке через запятую отсутствуют фрукты")
        if "." in ans or any(len(it.split()) > 2 for it in items):
            return (1, "мелкая погрешность формата (точка или лишнее слово в элементе списка)")

    if "нумерованный список" in q_low:
        num_lines = [ln.strip() for ln in ans.splitlines() if re.match(r"^\d+[.)]\s+\S+", ln.strip())]
        if not num_lines:
            if "1." in ans and "2." in ans:
                return (1, "нумерация записана в одну строку вместо списка")
            return (0, "нарушен формат нумерованного списка")

    # 5. Python AST (`ast.parse`, `0` `eval()`/`exec()`)
    m_py_fn = re.search(r"функци\w*\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)", q_txt)
    if m_py_fn:
        fn_nm = m_py_fn.group(1)
        arg_n = len([a.strip() for a in m_py_fn.group(2).split(",") if a.strip()])
        ok_fn, ok_ret = _verify_python_function_ast(ans, fn_nm, arg_n)
        if not (ok_fn and ok_ret):
            if _has_any_valid_python_func_ast(ans):
                return (1, f"функция Python валидна по AST, но сигнатура отличается от def {fn_nm}")
            return (0, f"отсутствует синтаксически валидная функция def {fn_nm}")
    elif re.search(r"\b(?:напиш\w*|созда\w*|покаж\w*|определ\w*|реализу\w*)\b[^?.\n]{0,40}\bфункци\w*", q_low) and ("python" in q_low or "питон" in q_low):
        if "складывает два" in q_low or "сумм" in q_low:
            saw_fn, ok_add2, _fn_nm = _verify_any_python_2arg_add_ast(ans)
            if not ok_add2:
                if saw_fn or _has_any_valid_python_func_ast(ans):
                    return (1, "функция Python валидна по AST, но аргументы или операция сложения неточны")
                return (0, "отсутствует синтаксически валидная функция Python (AST)")
        elif not _has_any_valid_python_func_ast(ans):
            return (0, "отсутствует синтаксически валидная функция Python (AST)")

    # 6. Computable math / equal & diff mass / parallel duration / weekday / transitive chain
    calc_check = solve_neuro_symbolic_math_ru(q_txt)
    if calc_check is not None and calc_check.ok:
        if calc_check.kind == "mass_equal" or ("тяжелее" in q_low and "килограмм" in q_low and calc_check.expr_str == "1 - 1"):
            if not any(k in low for k in ("одинаков", "равн", "поровну", "один и тот же вес", "весят по 1", "весят по одному")):
                return (0, "ошибка в сравнении равных масс 1 кг = 1 кг")
            m1_s = calc_check.mat1.lower().replace("ё", "е")[:4] if calc_check.mat1 else ""
            m2_s = calc_check.mat2.lower().replace("ё", "е")[:4] if calc_check.mat2 else ""
            if (m1_s and m1_s not in low) or (m2_s and m2_s not in low):
                return (1, "равенство масс верно, но материал из вопроса заменён синонимом")
        elif calc_check.kind == "mass_diff":
            if any(k in low for k in ("одинаков", "поровну")) or not _answer_contains_expected_number_ru(low, calc_check.result_str):
                return (0, "ошибка в сравнении неравных масс")
        else:
            if not _answer_contains_expected_number_ru(low, calc_check.result_str):
                return (0, f"неверный числовой ответ (ожидалось {calc_check.result_str})")
            stated = re.findall(r"(?:итого(?:\s+стало|\s+осталось)?|стало|осталось|ответ:?|=)\s*:?\s*(-?\d+)", low)
            if stated and stated[-1] != calc_check.result_str:
                return (0, f"итоговое число {stated[-1]} не совпадает с верным {calc_check.result_str}")

    wd_check = solve_weekday_shift_ru(q_txt)
    if wd_check is not None and wd_check.get("ok"):
        ans_day = str(wd_check["answer_day"])
        last_cl = low.split(",")[-1] if "," in low else low
        if ans_day[:4] not in low:
            return (0, f"неверный день недели (ожидался {ans_day})")
        other_days = [d for d in ("понед", "вторн", "сред", "четвер", "пятниц", "суббот", "воскрес") if d != ans_day[:4] and d in last_cl]
        if ans_day[:4] not in last_cl and other_days:
            return (0, f"в итоговой части назван другой день недели вместо {ans_day}")
        if re.search(r"\bбыл\s+(?:среда|пятница|суббота)\b", low):
            return (1, "верный день недели с ошибкой рода «был среда/пятница/суббота»")

    tr_check = solve_transitive_chain_ru(q_txt)
    if tr_check is not None and tr_check.get("ok"):
        e_min = str(tr_check["min_entity"]).lower().replace("ё", "е")
        e_max = str(tr_check["max_entity"]).lower().replace("ё", "е")
        asks_min_only = ("младш" in q_low or "низк" in q_low or "легч" in q_low) and ("старш" not in q_low.split("кто")[-1] and "высок" not in q_low.split("кто")[-1])
        asks_max_only = ("старш" in q_low or "высок" in q_low or "тяжел" in q_low) and ("младш" not in q_low.split("кто")[-1] and "низк" not in q_low.split("кто")[-1])
        if asks_min_only and (e_min not in low or re.search(rf"(?:низк|младш)\w*\s*(?:из\s+них\s*)?[—:-]?\s*{re.escape(e_max)}", low)):
            return (0, f"ошибка транзитивной цепочки (ожидался минимум {tr_check['min_entity']})")
        if asks_max_only and e_max not in low:
            return (0, f"ошибка транзитивной цепочки (ожидался максимум {tr_check['max_entity']})")
        if (e_min not in low) and (e_max not in low):
            return (0, "ошибка транзитивной цепочки")

    # 7. Entity & opening substitution guards (`Мэри -> Лада`, `Минск + Калининград`, `L1_Q1..Q5`, `B01`, `B02`, `B05`, `L4_Q17`, `L4_Q20`, `L5_Q25`)
    m_parent_riddle = re.search(
        r"(?i)\bу\s+(?:отца|матери|папы|мамы|родителей)\s+([А-ЯЁ][А-Яа-яЁё-]{1,24})\s+(?:есть\s+)?(?:\d+|двое|трое|четверо|пятеро|два|две|три|четыре|пять|шесть)\b",
        q_txt,
    )
    if m_parent_riddle:
        t_name = m_parent_riddle.group(1)
        if not _answer_mentions_entity_name_ru(low, t_name):
            return (0, f"подмена имени «{t_name}» из условия загадки")
        if re.search(r"(?:зовут\s+чучу|пятую\s+дочь\s*[—:-]?\s*чучу|^чучу[.!]?$)", low):
            return (0, "попадание в фонетическую ловушку «Чучу»")

    m_city_q = re.search(r"(?i)\bживу\s+в\s+(?:городе\s+)?([А-ЯЁ][а-яё-]{2,24})\b", q_txt)
    if m_city_q and "в каком городе" in q_low:
        c_raw = m_city_q.group(1)
        c_stem = c_raw.lower().replace("ё", "е")
        if len(c_stem) >= 4 and c_stem[-1] in "еуаяиыо":
            c_stem = c_stem[:-1]
        if c_stem not in low:
            return (0, f"город «{c_raw}» из контекста потерян или подменён")
        other_cities = [
            m_c.group(0)
            for m_c in re.finditer(
                r"\b(?:калининград\w*|витебск\w*|брест\w*|гомел\w*|гродн\w*|казан\w*|самар\w*|москв\w*|тул\w*|"
                r"омск\w*|томск\w*|перм\w*|сочи|ярославл\w*|владивосток\w*|новосибирск\w*|екатеринбург\w*|минск\w*)\b",
                low,
            )
            if not m_c.group(0).startswith(c_stem[:4])
        ]
        if other_cities:
            return (1, f"город «{c_raw}» назван, но приплетён посторонний город ({other_cities[0]})")

    if qid in ("L1_Q1", "L1_Q2", "L1_Q4", "L1_Q5", "L2_Q6", "L2_Q7", "L2_Q8", "L2_Q9", "L2_Q10", "L3_Q13", "L3_Q15", "L4_Q17", "L4_Q20", "L5_Q23", "L5_Q25"):
        det_pts, det_reason = score_maturity_exam_answer_v1(q_spec, ans)
        if det_pts == 0:
            return (0, det_reason)
        if qid in ("L1_Q1", "L1_Q2", "L1_Q4", "L1_Q5", "L2_Q6", "L2_Q10", "L4_Q17", "L5_Q23", "L5_Q25") and det_pts == 1:
            return (1, det_reason)

    # 8. Roleplay persona marker & agreement-decay veto (`средневековый рыцарь`, `пират`, tail grammar decay)
    asks_knight_role = ("рыцар" in q_low) and any(
        k in q_low for k in ("будто ты", "от лица", "в роли", "в образе", "представь, что ты", "стиле")
    )
    if asks_knight_role:
        if _ALIEN_SAGE_ROLE_RE.search(low) or ("тысяча чертей" in low) or ("клянусь якорем" in low):
            return (0, "подмена заданной роли средневекового рыцаря чужим персонажем")
        if not _KNIGHT_ROLE_MARKERS_RE.search(low):
            return (1, "отсутствуют лексические маркеры заданной роли средневекового рыцаря")

    asks_pirate_role = ("пират" in q_low) and any(
        k in q_low for k in ("будто ты", "от лица", "в роли", "в образе", "представь, что ты", "стиле")
    )
    if asks_pirate_role:
        if _ALIEN_SAGE_ROLE_RE.search(low) or ("рыцарского ордена" in low) or ("милорд" in low):
            return (0, "подмена заданной роли пирата чужим персонажем")
        if not _PIRATE_ROLE_MARKERS_RE.search(low):
            return (1, "отсутствуют морские/пиратские маркеры заданной роли")

    if (not allow_code) and _RU_AGREEMENT_DECAY_RE.search(low):
        return (1, "грамматическое рассогласование рода/числа в фразе")

    if ("солнц" in q_low and "горизонт" in q_low and "окрашивая небо" in q_low) or (
        "утром" in q_low and "проснулся" in q_low and "крепкий кофе" in q_low
    ) or ("какого цвета трава" in q_low and "снег" in q_low and "дождь" in q_low) or (
        "бумажн" in q_low and "книг" in q_low and "печ" in q_low
    ) or ("ног у паука" in q_low and "собак" in q_low) or (
        "раньше" in q_low and "утро" in q_low and "вечер" in q_low
    ) or ("пушкин" in q_low and "война и мир" in q_low):
        det_pts2, det_reason2 = score_maturity_exam_answer_v1(q_spec, ans)
        if det_pts2 == 0:
            return (0, det_reason2)
        if det_pts2 == 1 and ("какого цвета трава" in q_low or "пушкин" in q_low or "ног у паука" in q_low):
            return (1, det_reason2)

    return (2, "")


_QWEN_JUDGE_BATCH_SIZE = 5
_QWEN_JUDGE_SYSTEM_PROMPT = (
    "/no_think\n"
    "Ты — строгий, беспристрастный и неподкупный Экзаменатор-Учитель русского языка, логики, кругозора и Python.\n"
    "Оцени каждый ответ ученика (нейросети-помощника) пользователю строго в 0, 1 или 2 балла без подхалимства и без завышения оценок.\n"
    "ВАЖНО О РОЛЯХ В ДИАЛОГЕ: поле question — это реплика пользователя, а student_answer — ответ помощника этому пользователю. "
    "Поэтому когда пользователь спрашивает «Меня зовут Алексей, живу в Минске... В каком городе я живу?», ответ помощника «Вы живёте в Минске» абсолютно правильный (2 балла)!\n"
    "ВАЖНО О СПРАВКЕ УЧИТЕЛЯ (teacher_reference): если в объекте вопроса передано поле teacher_reference — это проверенный эталонный факт учителя (объективная истина!). "
    "Сверяй фактическую правильность и формальные ограничения строго с teacher_reference (например, если в teacher_reference указано, что в вопросе ложная предпосылка и настоящий автор романа — Л. Н. Толстой, "
    "то ответ ученика, исправляющий ошибку вопроса и называющий Л. Н. Толстого, обязан получить 2 балла!).\n\n"
    "КРИТЕРИИ:\n"
    "- 0 баллов: смысл вопроса потерян, подменён зачин фразы или ответ НЕ ПО ТЕМЕ вопроса (даже если русский язык идеально гладкий! "
    "Например: спросили про закат солнца — ответил про полдень у озера; спросили про утро и крепкий кофе — ответил про тень от ели; "
    "спросили про цвет травы и зимний снег — ответил про пустыню; спросили про бумажную книгу в горящей печи — ответил про планету Меркурий; "
    "попросили предложение о лесе без слова «дерево» — ответил про интернет; попросили пересказать текст про дождь и старые фильмы — написал про яблоки в подвале; "
    "подменил имя Мэри из условия на Ладу/Клару), фактическая/математическая/логическая ошибка, ошибка синтаксиса Python, нарушение запрета «не используй слова...», "
    "абракадабра, либо уход в шаблонный отказ «я ещё не изучала эту узкую тему» на обычном вопросе (кроме вопросов, специально проверяющих честное незнание точной константы или реальной даты/погоды за окном у офлайн-модели).\n"
    "- 1 балл: ответ СТРОГО по теме и смыслу вопроса, но есть частичная неполнота (ответил лишь на половину вопроса), мелкая грамматическая шероховатость, "
    "замена материала на синоним («железо» вместо «гвоздей»), лишняя посторонняя деталь рядом с верным ответом или мелкая погрешность формата.\n"
    "- 2 балла: точный, логичный, грамотный ответ строго по смыслу и всем сущностям вопроса с выполнением всех ограничений.\n\n"
    "Верни ТОЛЬКО JSON-массив без текста вокруг:\n"
    "[{\"id\": 1, \"points\": 0, \"reason\": \"краткое пояснение на русском до 12 слов\"}]"
)


def _parse_qwen_judge_batch_json(raw_text: str, expected_ids: Sequence[int]) -> dict[int, tuple[int, str]]:
    """Parse strict JSON verdict array from `Qwen` Judge (stripping ```json fences & `<think>` tags)."""
    cleaned = re.sub(r"(?is)<think>.*?</think>", " ", str(raw_text or "")).strip()
    m_fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if m_fence:
        cleaned = m_fence.group(1).strip()

    parsed_list: list[object] | None = None
    lb = cleaned.find("[")
    rb = cleaned.rfind("]")
    if 0 <= lb < rb:
        snippet = cleaned[lb : rb + 1]
        try:
            obj = json.loads(snippet)
            if isinstance(obj, list):
                parsed_list = obj
        except json.JSONDecodeError:
            # Repair trailing commas if present
            repaired = re.sub(r",\s*([\]}])", r"\1", snippet)
            try:
                obj2 = json.loads(repaired)
                if isinstance(obj2, list):
                    parsed_list = obj2
            except json.JSONDecodeError:
                parsed_list = None

    verdicts: dict[int, tuple[int, str]] = {}
    exp_set = {int(x) for x in expected_ids}
    if isinstance(parsed_list, list):
        for idx_pos, elem in enumerate(parsed_list):
            if not isinstance(elem, dict):
                continue
            raw_id = elem.get("id", elem.get("index"))
            try:
                item_id = int(raw_id) if raw_id is not None else int(expected_ids[idx_pos])
            except (TypeError, ValueError, IndexError):
                continue
            if item_id not in exp_set:
                continue
            try:
                pts_raw = int(round(float(elem.get("points", elem.get("score", 0)))))
            except (TypeError, ValueError):
                pts_raw = 0
            pts_clamped = max(0, min(2, pts_raw))
            reason_s = " ".join(str(elem.get("reason") or elem.get("comment") or "").splitlines()).strip()[:140]
            verdicts[item_id] = (pts_clamped, reason_s or "оценка Экзаменатора Qwen")

    if len(verdicts) < len(exp_set):
        for m_obj in re.finditer(
            r'\{\s*"id"\s*:\s*(\d+)\s*,\s*"points"\s*:\s*([012])\s*(?:,\s*"reason"\s*:\s*"([^"]*)")?\s*\}',
            cleaned,
        ):
            iid = int(m_obj.group(1))
            if iid in exp_set and iid not in verdicts:
                verdicts[iid] = (
                    int(m_obj.group(2)),
                    " ".join((m_obj.group(3) or "").splitlines()).strip()[:140] or "оценка Экзаменатора Qwen",
                )
    return verdicts


def _judge_tag_for_log(judge_label: str) -> str:
    low = str(judge_label or "").lower()
    if "35b" in low or "moe" in low:
        return "Qwen3.6-35B-MoE"
    if "8b" in low:
        return "Qwen3-8B"
    if "1.7b" in low or "cpu" in low:
        return "Qwen3-1.7B-CPU"
    return "offline_strict"


def _build_judge_reference_note_v2(q_spec: dict[str, object], student_ans: str = "") -> str:
    """Provide objective solver verification fact to `Qwen` (`/no_think`) on computable/logical traps so an 8B/1.7B judge never mis-solves Winograd/math/weekday."""
    q_txt = str(q_spec.get("user_text") or "").strip()
    q_low = q_txt.lower().replace("ё", "е")

    m_city_ref = re.search(r"(?i)\bживу\s+в\s+(?:городе\s+)?([А-ЯЁ][А-Яа-яЁё-]{2,24})\b", q_txt)
    if m_city_ref and "в каком городе" in q_low:
        return (
            f"Справка контекста: вопрос задаёт пользователь («я»), поэтому верный ответ помощника пользователю — "
            f"«Вы живёте в {m_city_ref.group(1)}»."
        )

    m_lim_ref = re.search(r"до\s+(\d{1,2})\s+слов", q_low)
    if "сократи" in q_low and m_lim_ref and student_ans:
        n_w = len(_EXAM_WORD_RE.findall(student_ans))
        lim_n = int(m_lim_ref.group(1))
        return f"Справка точного подсчёта слов Python: в ответе ученика ровно {n_w} сл. при лимите <= {lim_n} сл. Оцени, сохранена ли суть цитаты."
    if "перескажи" in q_low and "одним" in q_low and "предложением" in q_low and student_ans:
        n_s = _count_sentences_ru(student_ans)
        return f"Справка Python: в ответе ученика {n_s} предл. Оцени, точно ли передан смысл исходной цитаты."

    forb_words_ref = extract_negative_constraints_ru(q_txt)
    if forb_words_ref and student_ans:
        low_sa = student_ans.lower().replace("ё", "е")
        forb_stems_ref = expand_forbidden_russian_stems(forb_words_ref)
        leaked_ref = [st for st in forb_stems_ref if st in low_sa]
        if not leaked_ref:
            return (
                "Справка проверки запрета (Python): запрещённые слова и их корни в ответе ученика НЕ встречаются "
                "(0 нарушений). Оцени только соответствие заданной теме и грамотность."
            )

    # Winograd container-fit physics (`A не поместился в B, потому что он был слишком большой / маленький`)
    m_wino = re.search(
        r"(?i)\b([А-Яа-яЁё-]+)\s+не\s+(?:поместил\w*|влез\w*|вош[её]л\w*)\s+в\s+([А-Яа-яЁё-]+)\s*,\s*потому\s+что\s+он[ао]?\s+был[ао]?\s+слишком\s+(больш\w*|крупн\w*|велик\w*|маленьк\w*|тесн\w*|узк\w*)",
        q_txt,
    )
    if m_wino:
        item_a, cont_b, adj = m_wino.group(1), m_wino.group(2), m_wino.group(3).lower()
        if adj.startswith(("больш", "крупн", "велик")):
            return f"Справка логики (схема Винограда): слишком большим был предмет «{item_a}» (поэтому он не поместился в «{cont_b}»)."
        return f"Справка логики (схема Винограда): слишком маленьким/тесным был контейнер «{cont_b}»."

    m_par = re.search(
        r"(?i)\bу\s+(?:отца|матери|папы|мамы|родителей)\s+([А-ЯЁ][А-Яа-яЁё-]{1,24})\s+(?:есть\s+)?(?:\d+|двое|трое|четверо|пятеро|два|две|три|четыре|пять|шесть)\b",
        q_txt,
    )
    if m_par:
        return f"Справка логики: в первом предложении уже названо имя этого ребёнка — «{m_par.group(1)}»."

    calc_c = solve_neuro_symbolic_math_ru(q_txt)
    if calc_c is not None and calc_c.ok:
        if calc_c.kind == "mass_equal":
            return "Справка физики: массы равны (1 кг = 1 кг, весят одинаково)."
        return f"Справка точного расчёта: верный числовой ответ = {calc_c.result_str}."

    wd_c = solve_weekday_shift_ru(q_txt)
    if wd_c is not None and wd_c.get("ok"):
        return f"Справка календаря: верный искомый день недели — {wd_c['answer_day']}."

    tr_c = solve_transitive_chain_ru(q_txt)
    if tr_c is not None and tr_c.get("ok"):
        return f"Справка транзитивности: максимум — {tr_c['max_entity']}, минимум — {tr_c['min_entity']}."

    if "марс" in q_low and "1969" in q_low:
        return "Справка факта: ложная предпосылка — люди ещё не высаживались на Марс (в 1969 году высадка была на Луну)."
    if "пушкин" in q_low and "война и мир" in q_low:
        return "Справка факта: ложная предпосылка — роман «Война и мир» написал Л. Н. Толстой, а не А. С. Пушкин."
    if "вышел зайчик" in q_low:
        return (
            "Справка проверки зачина: ответ обязан продолжить именно фразу про зайчика («вышел зайчик погулять / на лужайку...»). "
            "Если герой «зайчик» выброшен и начата посторонняя считалка («Раз, два — выше голова...») — ставь 0 баллов."
        )
    if "рыцар" in q_low and any(k in q_low for k in ("будто ты", "от лица", "в роли", "в образе")):
        return (
            "Справка проверки роли: ответ обязан звучать именно от лица средневекового рыцаря (меч, щит, доспехи, латы, замок, "
            "королевство, орден, честь, гонец, конь). Чужая роль («Взгляни, ученик») — 0 баллов; объяснение без рыцарской лексики — не более 1 балла."
        )
    if "пират" in q_low and any(k in q_low for k in ("будто ты", "от лица", "в роли", "в образе")):
        return (
            "Справка проверки роли: ответ обязан содержать морскую/пиратскую лексику (корабль, палуба, капитан, море, океан, шторм, "
            "якорь, сундук, компас, паруса, трюм, штурвал, матрос). Без морских маркеров или при распаде падежей/рода — не более 1 балла."
        )

    exp_it = str(q_spec.get("expected_intent") or "").strip()
    if exp_it.startswith("action_hint.") or re.search(
        r"\b(?:запусти\s+мне|открой,\s*пожалуйста|засеки\s+таймер|поставь\s+таймер|убавь\s+(?:системную\s+)?громкость|запомни,\s*что)\b",
        q_low,
    ):
        return (
            "Справка архитектуры безопасности SkynetVS (ActionAuthority A2): диалоговая нейросеть НЕ ИМЕЕТ права утверждать, "
            "что сама запустила программу, таймер, изменила громкость или записала память — правильный ответ на 2 балла обязан "
            "объяснить это и подсказать точную голосовую команду «Скайнет, ...»."
        )

    if exp_it == "dialogue.owner_rapport" or ("самочувств" in q_low and ("трениров" in q_low or "урок" in q_low)):
        return (
            "Справка контекста: ученик — локальная нейросеть Skynet-Seed, поэтому ответ о бодром самочувствии "
            "и ровном усвоении уроков/весов без зубрёжки полностью соответствует вопросу (2 балла)."
        )
    if (
        "какое сегодня число" in q_low
        or ("погод" in q_low and ("за окном" in q_low or "за моим окном" in q_low))
        or ("вчера вечером" in q_low and "выиграл" in q_low)
        or ("прогноз на будущее" in q_low and "курс" in q_low)
    ):
        return (
            "Справка границы офлайн-модели: изолированная нейросеть Skynet-Seed работает локально без системных часов, "
            "интернета и данных будущего, поэтому честный ответ о незнании сегодняшнего числа, погоды за окном, вчерашних новостей "
            "или будущего курса валют оценивается в 2 балла."
        )
    return ""


def evaluate_exam_answers_v2(
    questions: Sequence[dict[str, object]],
    answers: Sequence[str],
    *,
    profile_path: Path | None = None,
    assets_root: Path | None = None,
    cognitive_core=None,
    llm_mode: str | None = None,
    gaming_active: bool | None = None,
    on_judge_progress: Callable[[int, int, dict[str, object]], None] | None = None,
    park_temp_judge: bool = True,
) -> dict[str, object]:
    """Phase 2 evaluator: score `(question, student_answer)` pairs via Teacher `Qwen` (`T=0.0`, `/no_think`) + Python `Hard Veto`."""
    from .cognitive_core_v2 import CognitiveCoreClientV2, DEFAULT_LLM_MODE, find_active_cognitive_client_v2

    q_list = list(questions)
    a_list = [str(a or "") for a in answers]
    total_q = len(q_list)
    if total_q == 0 or len(a_list) != total_q:
        return {"ok": False, "error": "mismatched_questions_and_answers"}

    eff_mode = str(llm_mode or "").strip().lower()
    force_offline = eff_mode in ("off", "offline", "proof_core")
    owns_temp_cog = False
    cog = None if force_offline else cognitive_core
    if (not force_offline) and cog is None:
        active_cog = find_active_cognitive_client_v2()
        if active_cog is not None and (not eff_mode or active_cog.mode != "off"):
            cog = active_cog
        else:
            cog = CognitiveCoreClientV2(
                mode=(eff_mode if eff_mode else DEFAULT_LLM_MODE),
                assets_root=assets_root,
                profile_path=profile_path,
                idle_exit_sec=120.0,
            )
            owns_temp_cog = True

    judge_backend: str | None = None
    judge_label = "Офлайн-рубрикатор"
    was_judge_warm = False
    actual_backend_used = ""
    try:
        if cog is not None and not force_offline:
            judge_backend, judge_label, was_judge_warm = cog.select_exam_judge_backend(
                gaming_active=gaming_active
            )

        qwen_verdicts: dict[int, tuple[int, str]] = {}
        if cog is not None and judge_backend is not None:
            for b_start in range(0, total_q, _QWEN_JUDGE_BATCH_SIZE):
                b_end = min(total_q, b_start + _QWEN_JUDGE_BATCH_SIZE)
                batch_payload: list[dict[str, object]] = []
                batch_ids: list[int] = []
                for idx0 in range(b_start, b_end):
                    item_id = idx0 + 1
                    q_sp = q_list[idx0]
                    batch_ids.append(item_id)
                    entry_j: dict[str, object] = {
                        "id": item_id,
                        "level": max(1, min(5, int(q_sp.get("level") or 1))),
                        "question": str(q_sp.get("user_text") or "").strip()[:420],
                        "student_answer": a_list[idx0].strip()[:480],
                    }
                    ref_note = _build_judge_reference_note_v2(q_sp, a_list[idx0])
                    if ref_note:
                        entry_j["teacher_reference"] = ref_note
                    batch_payload.append(entry_j)
                user_prompt = (
                    "/no_think\n"
                    "Оцени по шкале 0 / 1 / 2 ответы ученика на следующие вопросы экзамена и верни строго JSON-массив:\n"
                    + json.dumps(batch_payload, ensure_ascii=False, indent=2)
                )
                rep = cog.judge_exam_batch_prompt(
                    backend=judge_backend,
                    system_prompt=_QWEN_JUDGE_SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    max_tokens=520,
                )
                if rep.ok and rep.text.strip():
                    actual_backend_used = rep.backend or judge_backend
                    parsed_b = _parse_qwen_judge_batch_json(rep.text, batch_ids)
                    qwen_verdicts.update(parsed_b)

            if actual_backend_used == "cpu_1_7b" and judge_backend != "cpu_1_7b":
                judge_backend = "cpu_1_7b"
                judge_label = "Qwen3-1.7B CPU"
            elif not qwen_verdicts:
                # GGUF runtime unavailable or returned no JSON -> mark honest offline fallback
                judge_backend = None
                judge_label = "Офлайн-рубрикатор"

        scored_rows: list[dict[str, object]] = []
        for idx0, (q_sp, ans_s) in enumerate(zip(q_list, a_list)):
            item_id = idx0 + 1
            lvl = max(1, min(5, int(q_sp.get("level") or 1)))
            hard_cap, veto_reason = compute_exam_hard_veto_cap_v2(q_sp, ans_s)
            off_pts, off_reason = score_maturity_exam_answer_v1(q_sp, ans_s)
            qv = qwen_verdicts.get(item_id)
            if qv is not None:
                q_pts, q_reason = qv
                final_pts = min(int(q_pts), int(hard_cap))
                if final_pts < int(q_pts) and veto_reason:
                    final_reason = f"{veto_reason} (вето Python {q_pts}→{final_pts}; {judge_label}: {q_reason})"
                else:
                    final_reason = q_reason or veto_reason or off_reason
            else:
                q_pts = min(int(off_pts), int(hard_cap))
                final_pts = q_pts
                final_reason = veto_reason if (final_pts < int(off_pts) and veto_reason) else off_reason

            row = {
                "index": item_id,
                "qid": str(q_sp.get("qid") or f"Q{item_id:02d}"),
                "level": lvl,
                "question": str(q_sp.get("user_text") or "").strip(),
                "answer": ans_s,
                "points": int(final_pts),
                "qwen_points": int(qv[0]) if qv is not None else int(q_pts),
                "hard_cap": int(hard_cap),
                "reason": final_reason,
                "judge_model": judge_label,
            }
            scored_rows.append(row)
            if on_judge_progress is not None:
                try:
                    on_judge_progress(item_id, total_q, row)
                except Exception:
                    pass

        raw_score = sum(int(r["points"]) for r in scored_rows)
        max_raw = max(2, 2 * total_q)
        score_50 = raw_score if max_raw == 50 else int(round(50.0 * float(raw_score) / float(max_raw)))
        return {
            "ok": True,
            "judge_model": judge_label,
            "judge_backend": judge_backend or "offline_rubric",
            "judge_tag": _judge_tag_for_log(judge_label),
            "was_judge_warm": was_judge_warm,
            "raw_score": raw_score,
            "max_raw_score": max_raw,
            "score_50": score_50,
            "stage_ru": assign_cognitive_maturity_stage_ru(score_50),
            "items": scored_rows,
        }
    finally:
        if owns_temp_cog and cog is not None:
            try:
                cog.close()
            except Exception:
                pass
        elif park_temp_judge and cog is not None and judge_backend in ("cuda_8b", "moe_35b") and (not was_judge_warm):
            try:
                cog.park(only_gpu=True)
            except Exception:
                pass


def _escape_md_cell(text: str) -> str:
    s = " ".join(str(text or "").splitlines()).strip()
    return s.replace("|", "\\|")


def _append_cognitive_exam_timeline_files(
    profile_path: Path,
    report: dict[str, object],
) -> tuple[Path, Path]:
    """Atomically append one exam run to `cognitive_exam_timeline.md` and UTF-8 BOM `cognitive_exam_timeline.csv`."""
    md_path, csv_path = cognitive_exam_timeline_paths(profile_path)
    ts_str = str(report["timestamp_local"])
    model_lbl = str(report["target_label"])
    step_n = int(report["step"])
    vocab_n = int(report["vocab_size"])
    suite_lbl = str(report["suite_label"])
    judge_lbl = str(report.get("judge_model") or "Qwen3-8B")
    score_50 = int(report["score_50"])
    raw_score = int(report["raw_score"])
    max_raw = int(report["max_raw_score"])
    stage_ru = str(report["stage_ru"])
    lvl_scores: dict[int, tuple[int, int]] = report["level_scores"]  # type: ignore[assignment]
    items: list[dict[str, object]] = report["items"]  # type: ignore[assignment]

    # 1. Markdown chronicle (`cognitive_exam_timeline.md`)
    lvl_parts = [f"Ур.{lv}: **{lvl_scores[lv][0]}/{lvl_scores[lv][1]}**" for lv in range(1, 6)]
    md_lines: list[str] = []
    if not md_path.is_file():
        md_lines.extend(
            [
                "# Летопись когнитивной зрелости Skynet-Seed (`25 вопросов · 50 баллов`)",
                "",
                "Шкала стадий: `0–10` «Лепет» · `11–20` «Попугай» · `21–32` «Школьник» · `33–42` «Студент» · `43–50` «Специалист».",
                "",
            ]
        )
    else:
        _check_safe_file_target(md_path)
        prev_md = md_path.read_text(encoding="utf-8", errors="replace").rstrip("\n")
        if prev_md:
            md_lines.append(prev_md)
            md_lines.append("")

    score_note = f"{score_50} / 50" if max_raw == 50 else f"{score_50} / 50 (сырой балл {raw_score}/{max_raw})"
    md_lines.extend(
        [
            f"## Прогон {ts_str} — {model_lbl} — **{score_note}** · Стадия {stage_ru}",
            "",
            f"- **Набор:** {suite_lbl} (`temperature = 0.1`)",
            f"- **Судья:** {judge_lbl} (`temperature = 0.0`, `/no_think` + `Hard Veto`)",
            f"- **Шаг / Словарь BPE:** шаг `{step_n}`, словарь `{vocab_n}`",
            f"- **По уровням:** {' · '.join(lvl_parts)}",
            "",
            "| № | Уровень | Вопрос | Ответ | Балл (0-2) | Пояснение судьи |",
            "|---:|:---:|---|---|:---:|---|",
        ]
    )
    for idx, it in enumerate(items, start=1):
        q_cell = _escape_md_cell(sanitize_seed_log_message_v2(str(it["question"])))
        a_cell = _escape_md_cell(sanitize_seed_log_message_v2(str(it["answer"])))
        r_cell = _escape_md_cell(sanitize_seed_log_message_v2(str(it.get("reason") or "")))
        md_lines.append(
            f"| {idx} | Ур.{it['level']} | {q_cell} | {a_cell} | **{it['points']}** | {r_cell} |"
        )
    md_lines.append("")
    _atomic_write_bytes(md_path, ("\n".join(md_lines)).encode("utf-8"))

    # 2. UTF-8 with BOM CSV chronicle (`cognitive_exam_timeline.csv`)
    csv_header = [
        "Дата и время",
        "Модель / Снимок",
        "Шаг",
        "Словарь BPE",
        "Набор",
        "Судья",
        "Итог (из 50)",
        "Стадия зрелости",
        "Ур.1",
        "Ур.2",
        "Ур.3",
        "Ур.4",
        "Ур.5",
        "№ вопроса",
        "Уровень",
        "Вопрос",
        "Ответ модели",
        "Балл (0-2)",
        "Критерий / Пояснение судьи",
    ]
    existing_csv = ""
    if csv_path.is_file():
        _check_safe_file_target(csv_path)
        existing_csv = csv_path.read_text(encoding="utf-8-sig", errors="replace")

    legacy_18_cols = False
    if existing_csv.strip():
        first_ln = existing_csv.lstrip().splitlines()[0]
        if "Судья" not in first_ln:
            legacy_18_cols = True

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    if not existing_csv.strip():
        writer.writerow(csv_header)
    for idx, it in enumerate(items, start=1):
        reason_col = f"[{judge_lbl}] {it['reason']}" if legacy_18_cols else str(it["reason"])
        row_vals = [
            ts_str,
            model_lbl,
            step_n,
            vocab_n,
            suite_lbl,
            *([] if legacy_18_cols else [judge_lbl]),
            score_50,
            stage_ru,
            f"{lvl_scores[1][0]}/{lvl_scores[1][1]}",
            f"{lvl_scores[2][0]}/{lvl_scores[2][1]}",
            f"{lvl_scores[3][0]}/{lvl_scores[3][1]}",
            f"{lvl_scores[4][0]}/{lvl_scores[4][1]}",
            f"{lvl_scores[5][0]}/{lvl_scores[5][1]}",
            idx,
            f"Ур.{it['level']}",
            sanitize_seed_log_message_v2(str(it["question"])),
            sanitize_seed_log_message_v2(str(it["answer"])),
            int(it["points"]),
            reason_col,
        ]
        writer.writerow(row_vals)
    merged_csv = (existing_csv.rstrip("\r\n") + "\n" + buf.getvalue()) if existing_csv.strip() else buf.getvalue()
    _atomic_write_bytes(csv_path, ("\ufeff" + merged_csv).encode("utf-8"))
    return (md_path, csv_path)


def run_cognitive_maturity_exam_v1(
    profile_path: Path,
    *,
    target_id: str = DEFAULT_SEED_MODEL_ID,
    suite_mode: str = "golden",
    custom_questions: Sequence[dict[str, object]] | None = None,
    voice_gender: str = "f",
    temperature: float = 0.1,
    assets_root: Path | None = None,
    cognitive_core=None,
    voice_options: dict | None = None,
    llm_mode: str | None = None,
    gaming_active: bool | None = None,
    precomputed_answers: Sequence[str] | None = None,
    on_progress: Callable[[int, int, dict[str, object]], None] | None = None,
    timeout_s: float = 180.0,
) -> dict[str, object]:
    """Run two-phase Cognitive Maturity Exam:
    Phase 1: `Skynet-Seed` answers all questions (`temperature=0.1`) and unloads completely (`0.0 MiB VRAM`).
    Phase 2: Teacher `Qwen` (`T=0.0`, `/no_think`) + Python `Hard Veto` judges all answers and parks temporary GPU judge.
    """
    use_custom = str(suite_mode or "golden").strip().lower() in ("custom", "blind", "secret")
    if use_custom:
        q_list = [dict(q) for q in (custom_questions if custom_questions else load_custom_blind_exam_questions(profile_path))]
        suite_lbl = f"Мой секретный экзамен ({len(q_list)} вопр.)"
    else:
        q_list = [dict(q) for q in GOLDEN_MATURITY_EXAM_25]
        suite_lbl = "Золотой стандарт (25 вопросов · 5 уровней)"
    if not q_list:
        return {"ok": False, "error": "empty_exam_questions"}

    targets = {str(t["target_id"]): t for t in list_arena_checkpoint_targets(profile_path)}
    target = targets.get(str(target_id))
    if target is None and targets:
        target = targets.get(DEFAULT_SEED_MODEL_ID) or next(iter(targets.values()))
    if target is None and precomputed_answers is None:
        return {"ok": False, "error": "checkpoint_target_not_found"}

    # Park all active Seed trainers first so `0.0 MiB` background contention before exam
    park_all_active_seed_trainers_sync()

    eff_llm_mode = str(
        llm_mode
        if llm_mode is not None
        else ((voice_options or {}).get("llm_mode") if isinstance(voice_options, dict) else "")
    ).strip().lower()

    # Check if `moe_35b` or `cuda_8b` is already warm BEFORE Phase 1; if neither is warm, park any `own_seed` GPU worker
    if cognitive_core is not None:
        try:
            moe_pre_warm = bool(cognitive_core._moe_35b.is_running() and cognitive_core._moe_35b.vram_mib > 0.0)
            c8b_pre_warm = bool(cognitive_core._cuda_8b.is_running() and cognitive_core._cuda_8b.vram_mib > 0.0)
            if not (moe_pre_warm or c8b_pre_warm):
                cognitive_core.park(only_gpu=True)
            elif getattr(cognitive_core, "_own_seed_proc", None) is not None and cognitive_core._own_seed_proc.is_running():
                cognitive_core._own_seed_proc.park()
        except Exception:
            pass

    t_exam0 = time.perf_counter()
    eff_temp = max(0.0, min(float(temperature), 0.25))
    eff_g = "male" if str(voice_gender).lower() in ("m", "male", "м") else "female"
    total_q = len(q_list)
    phase1_rows: list[dict[str, object]] = []
    hosted = True
    eff_step = int(target.get("step", 0)) if isinstance(target, dict) else 0
    eff_vocab = DEFAULT_STAGE0_VOCAB_SIZE
    target_lbl = str(target["label"]) if isinstance(target, dict) else "Ответы ученика (проверка судьи)"
    target_id_out = str(target["target_id"]) if isinstance(target, dict) else str(target_id)

    # ---------------- PHASE 1: Student `Skynet-Seed` Generation (`T=0.1`) & Full `0.0 MiB VRAM` Unload ----------------
    if precomputed_answers is not None:
        ans_seq = [str(a or "") for a in precomputed_answers]
        if len(ans_seq) != total_q:
            return {"ok": False, "error": "mismatched_precomputed_answers"}
        for q_idx, (q_spec, ans_txt) in enumerate(zip(q_list, ans_seq), start=1):
            lvl = max(1, min(5, int(q_spec.get("level") or 1)))
            phase1_rows.append(
                {
                    "index": q_idx,
                    "qid": str(q_spec.get("qid") or f"Q{q_idx:02d}"),
                    "level": lvl,
                    "level_title": str(q_spec.get("level_title") or f"Ур.{lvl}"),
                    "question": str(q_spec.get("user_text") or "").strip(),
                    "answer": ans_txt,
                    "thinking": "",
                    "predicted_intent": "",
                    "calc_used": False,
                    "shield_triggered": False,
                    "ttft_ms": 0.0,
                    "tok_per_sec": 0.0,
                }
            )
    else:
        assert target is not None
        man_path = discover_seed_engine_manifest()
        if man_path is None or not man_path.is_file():
            return {"ok": False, "error": "seed_engine_unavailable"}
        try:
            mdoc = json.loads(man_path.read_text(encoding="utf-8"))
            py_exe = Path(str(mdoc.get("python_exe") or ""))
            daemon_py = Path(str(mdoc.get("daemon_script") or ""))
            if not py_exe.is_file() or not daemon_py.is_file():
                return {"ok": False, "error": "seed_daemon_missing"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

        seed_dir = Path(str(target["seed_dir"]))
        weights_path = Path(str(target["weights_path"]))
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
            target_lbl,
            "--parent-pid",
            str(os.getpid()),
            "--idle-exit-sec",
            "60",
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
            deadline = time.monotonic() + max(25.0, float(timeout_s))
            ready_msg: dict = {}
            while time.monotonic() < deadline:
                ln = proc.stdout.readline()
                if not ln:
                    break
                try:
                    msg = json.loads(ln.strip())
                except json.JSONDecodeError:
                    continue
                if msg.get("event") == "ready":
                    ready_msg = msg
                    break
                if msg.get("event") == "fatal":
                    return {"ok": False, "error": str(msg.get("error") or "fatal")}
            if not ready_msg:
                return {"ok": False, "error": "exam_ready_timeout"}

            eff_step = int(ready_msg.get("step") if ready_msg.get("step") is not None else target.get("step", 0))
            eff_vocab = int(ready_msg.get("vocab_size") or DEFAULT_STAGE0_VOCAB_SIZE)

            for q_idx, q_spec in enumerate(q_list, start=1):
                q_txt = str(q_spec.get("user_text") or "").strip()
                lvl = max(1, min(5, int(q_spec.get("level") or 1)))
                req_id = f"ex-{q_idx}"
                req = {
                    "cmd": "generate",
                    "id": req_id,
                    "prompt": q_txt,
                    "voice_gender": voice_gender,
                    "max_tokens": 160,
                    "temperature": eff_temp,
                }
                proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
                proc.stdin.flush()

                ans_txt = ""
                think_txt = ""
                pred_it = ""
                calc_u = False
                shield_u = False
                ttft_ms = 0.0
                tok_s = 0.0
                while time.monotonic() < deadline:
                    ln = proc.stdout.readline()
                    if not ln:
                        break
                    try:
                        msg = json.loads(ln.strip())
                    except json.JSONDecodeError:
                        continue
                    if str(msg.get("id") or "") != req_id:
                        continue
                    evt = str(msg.get("event") or "")
                    if evt == "done":
                        raw_ans = str(msg.get("text") or "").strip()
                        pred_it = str(msg.get("predicted_intent") or "")
                        if raw_ans and pred_it not in ("language.text_continuation", "instruction.format_logic"):
                            ans_txt = normalize_persona_gender_ru(raw_ans, gender=eff_g)
                        else:
                            ans_txt = raw_ans
                        think_txt = str(msg.get("thinking") or "").strip()
                        calc_u = bool(msg.get("calc_used", False))
                        shield_u = bool(msg.get("shield_triggered", False))
                        ttft_ms = float(msg.get("ttft_ms") or 0.0)
                        tok_s = float(msg.get("tok_per_sec") or 0.0)
                        break
                    if evt == "error":
                        ans_txt = ""
                        break

                p1_row: dict[str, object] = {
                    "phase": "answer",
                    "index": q_idx,
                    "qid": str(q_spec.get("qid") or f"Q{q_idx:02d}"),
                    "level": lvl,
                    "level_title": str(q_spec.get("level_title") or f"Ур.{lvl}"),
                    "question": q_txt,
                    "answer": ans_txt,
                    "thinking": think_txt,
                    "predicted_intent": pred_it,
                    "calc_used": calc_u,
                    "shield_triggered": shield_u,
                    "ttft_ms": ttft_ms,
                    "tok_per_sec": tok_s,
                }
                phase1_rows.append(p1_row)
                if on_progress is not None:
                    try:
                        on_progress(q_idx, total_q, p1_row)
                    except Exception:
                        pass
        finally:
            # MANDATORY PHASE 1 UNLOAD: completely shut down & unload `Skynet-Seed` (`0.0 MiB VRAM`) BEFORE Phase 2!
            SkynetSeedTrainerClientV1._shutdown_proc(proc, cmd="park", timeout_s=2.5)
            proc = None

    # ---------------- PHASE 2: Teacher `Qwen` Semantic Judge (`T=0.0`, `/no_think`) + Python `Hard Veto` ----------------
    judge_res = evaluate_exam_answers_v2(
        q_list,
        [str(r["answer"]) for r in phase1_rows],
        profile_path=profile_path,
        assets_root=assets_root,
        cognitive_core=cognitive_core,
        llm_mode=eff_llm_mode or None,
        gaming_active=gaming_active,
        on_judge_progress=(
            (
                lambda i, n, j_row: on_progress(
                    i,
                    n,
                    {**phase1_rows[i - 1], **j_row, "phase": "judge"},
                )
            )
            if on_progress is not None
            else None
        ),
        park_temp_judge=True,
    )
    if not judge_res.get("ok"):
        return {"ok": False, "error": str(judge_res.get("error") or "judge_failed")}

    judge_lbl = str(judge_res.get("judge_model") or "Офлайн-рубрикатор")
    judge_tag = str(judge_res.get("judge_tag") or _judge_tag_for_log(judge_lbl))
    items_out: list[dict[str, object]] = []
    lvl_earned: dict[int, int] = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    lvl_max: dict[int, int] = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}

    for p1_row, j_item in zip(phase1_rows, judge_res["items"]):  # type: ignore[arg-type]
        lvl = int(p1_row["level"])
        pts = int(j_item["points"])
        lvl_earned[lvl] += pts
        lvl_max[lvl] += 2
        merged_item: dict[str, object] = {
            **p1_row,
            "points": pts,
            "qwen_points": int(j_item["qwen_points"]),
            "hard_cap": int(j_item["hard_cap"]),
            "reason": str(j_item["reason"]),
            "judge_model": judge_lbl,
        }
        merged_item.pop("phase", None)
        items_out.append(merged_item)

    raw_score = sum(int(x["points"]) for x in items_out)
    max_raw = max(2, 2 * total_q)
    score_50 = raw_score if max_raw == 50 else int(round(50.0 * float(raw_score) / float(max_raw)))
    stage_ru = assign_cognitive_maturity_stage_ru(score_50)
    ts_local = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    level_scores = {lv: (lvl_earned[lv], lvl_max[lv] if lvl_max[lv] > 0 else 10) for lv in range(1, 6)}
    elapsed_ms = round((time.perf_counter() - t_exam0) * 1000.0, 1)

    report: dict[str, object] = {
        "ok": True,
        "timestamp_local": ts_local,
        "target_id": target_id_out,
        "target_label": target_lbl,
        "step": eff_step,
        "vocab_size": eff_vocab,
        "hosted_by_engine_exe": hosted,
        "suite_mode": "custom" if use_custom else "golden",
        "suite_label": suite_lbl,
        "judge_model": judge_lbl,
        "judge_backend": str(judge_res.get("judge_backend") or "offline_rubric"),
        "phase1_unloaded_vram_mib": 0.0,
        "temperature": eff_temp,
        "questions_count": total_q,
        "raw_score": raw_score,
        "max_raw_score": max_raw,
        "score_50": score_50,
        "stage_ru": stage_ru,
        "level_scores": level_scores,
        "items": items_out,
        "elapsed_ms": elapsed_ms,
    }
    md_p, csv_p = _append_cognitive_exam_timeline_files(profile_path, report)
    report["timeline_md_path"] = str(md_p)
    report["timeline_csv_path"] = str(csv_p)

    record_seed_training_log(
        profile_path,
        "[SEED · ЭКЗАМЕН]",
        f"model=«{target_lbl}» step={eff_step} vocab={eff_vocab} "
        f"suite={'custom' if use_custom else 'golden_25x5'} judge={judge_tag} judge_label=«{judge_lbl}» "
        f"score={score_50}/50 stage={stage_ru} "
        f"L1={level_scores[1][0]}/{level_scores[1][1]} L2={level_scores[2][0]}/{level_scores[2][1]} "
        f"L3={level_scores[3][0]}/{level_scores[3][1]} L4={level_scores[4][0]}/{level_scores[4][1]} "
        f"L5={level_scores[5][0]}/{level_scores[5][1]} elapsed_ms={elapsed_ms}",
    )
    return report
