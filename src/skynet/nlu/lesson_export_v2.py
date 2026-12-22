"""Approved Lessons Export Bridge (.exe -> JSON) for controlled sv-nlu-v2 curation.

Strict privacy (DLP) & provenance guarantees (A4 / I09 / R42):
- Reads ONLY owner-confirmed records from `host.memory.records()` that are NOT in `revoked`
  and pass cryptographic/integrity verification `host.memory.verify(...)`.
- Includes opaque `revoked_ids` (and `revoked_id_hashes`) from SQLite `revoked` so offline
  curation guarantees revoked lessons are never resurrected.
- Includes enabled personal scenarios from `scenarios_v2.json`.
- NEVER exports filesystem paths, Windows username, chat history, reminders, `.env`, logs,
  or the unapproved `examples` queue.
- Default export path is `<profile.path.parent>/exports-<profile.path.name>/approved-lessons-<YYYYMMDD-HHMMSS>.json`
  (0 writes inside `foundation-*`, atomic `.tmp` + `fsync` + `os.replace`, reparse-point check).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time

from ..knowledge import APPS, PHRASE_ACTIONS, PHRASE_READS
from ..lab_release import VERSION as LAB_RELEASE_VERSION
from .scenarios_v2 import load_scenarios_v2

APPROVED_LESSONS_SCHEMA = "sv-approved-lessons-v1"

_DRIVE_PATH_RE = re.compile(r"[A-Za-z]:[\\/]")
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9_.-]+\\")


def exports_dir(profile_path: Path) -> Path:
    """Return sibling export directory `exports-<profile.path.name>` outside `foundation-*`."""
    p = Path(profile_path)
    return p.parent / ("exports-" + p.name)


def _check_safe_export_path(profile_path: Path, target_path: Path) -> None:
    prof = Path(profile_path).resolve(strict=False)
    tgt = Path(target_path)
    if not tgt.is_absolute() or ".." in tgt.parts:
        raise ValueError("invalid_export_path")
    try:
        if tgt.resolve(strict=False).is_relative_to(prof):
            raise ValueError("r42_forbidden_inside_profile")
    except ValueError as exc:
        if str(exc) == "r42_forbidden_inside_profile":
            raise
    for p in (*reversed(tgt.parents), tgt):
        if os.path.lexists(p):
            st = p.lstat()
            if p.is_symlink() or (getattr(st, "st_file_attributes", 0) & 1024):
                raise ValueError("reparse_point_forbidden")


def map_lesson_to_nlu_v2_class(kind: str, value: str) -> str:
    """Map a verified `Lesson` (kind, value) to its canonical NLU v2 class label."""
    k = str(kind or "")
    v = str(value or "")
    if k == "phrase":
        if v in PHRASE_READS or v in PHRASE_ACTIONS:
            return v
        if v.isdecimal():
            return "SET_TIMER"
    elif k == "alias":
        if v in APPS.values():
            return "OPEN_APP"
    elif k == "duration":
        if v.isdecimal():
            return "SET_TIMER"
    return ""


def _collect_verified_lessons_and_revoked(host) -> tuple[list[dict], list[str]]:
    if host.closed:
        raise ValueError("retired")
    revoked_rows = host.profile.db.execute("SELECT id FROM revoked ORDER BY id").fetchall()
    revoked_ids: list[str] = []
    for r in revoked_rows:
        rid = str(r[0] or "").strip()
        if rid and rid.isprintable() and not _DRIVE_PATH_RE.search(rid) and not _UNC_PATH_RE.search(rid):
            revoked_ids.append(rid)
    revoked_set = set(revoked_ids)

    approved: list[dict] = []
    records = host.memory.records()
    # Group check via host.memory.resolve + host.memory.verify for cryptographic receipt validation
    verified_keys: dict[tuple[str, str, str], bool] = {}
    for rec in records:
        rid = str(rec.get("id") or "")
        if not rid or rid in revoked_set:
            continue
        kind = str(rec.get("kind") or "")
        ctx = str(rec.get("context") or "")
        name = str(rec.get("name") or "")
        val = str(rec.get("value") or "")
        key = (kind, ctx, name)
        if key not in verified_keys:
            ev = host.memory.resolve(kind, ctx, name)
            verified_keys[key] = bool(
                ev.state == "unique"
                and host.memory.verify(ev, kind, ctx, name)
            )
        if not verified_keys[key]:
            continue
        mapped_cls = map_lesson_to_nlu_v2_class(kind, val)
        if not mapped_cls:
            continue
        approved.append({
            "id": rid,
            "kind": kind,
            "context": ctx,
            "name": name,
            "value": val,
            "mapped_nlu_v2_class": mapped_cls,
            "provenance_verified": True,
        })
    approved.sort(key=lambda item: (item["context"], item["kind"], item["name"], item["id"]))
    return (approved, revoked_ids)


def approved_lessons_summary_v2(host) -> dict[str, int]:
    """Return lightweight counts for `LearningPage` export bridge card."""
    if host is None or host.closed:
        return {"approved_lessons": 0, "revoked_ids": 0, "approved_scenarios": 0}
    with host.lock:
        approved, revoked_ids = _collect_verified_lessons_and_revoked(host)
        scenarios = [s for s in load_scenarios_v2(host.profile.path) if s.enabled]
    return {
        "approved_lessons": len(approved),
        "revoked_ids": len(revoked_ids),
        "approved_scenarios": len(scenarios),
    }


def compute_payload_sha256_v2(payload_without_hash: dict) -> str:
    canonical = json.dumps(
        payload_without_hash,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def verify_approved_lessons_export_v2(doc: dict) -> tuple[bool, str]:
    """Verify schema, canonical `payload_sha256`, and strict DLP invariants of an export JSON dict."""
    if not isinstance(doc, dict):
        return (False, "invalid_json_object")
    if doc.get("schema") != APPROVED_LESSONS_SCHEMA:
        return (False, f"unsupported_schema:{doc.get('schema')!r}")
    claimed = doc.get("payload_sha256")
    if not isinstance(claimed, str) or not re.fullmatch(r"[0-9a-f]{64}", claimed):
        return (False, "invalid_payload_sha256")
    body = {k: v for k, v in doc.items() if k != "payload_sha256"}
    expected = compute_payload_sha256_v2(body)
    if claimed != expected:
        return (False, "payload_sha256_mismatch")
    forbidden_top_keys = {"examples", "chat", "reminders", "notices", "logs", "env", "profile_path", "username"}
    if forbidden_top_keys & set(doc.keys()):
        return (False, "dlp_forbidden_keys")
    serialized = json.dumps(doc, ensure_ascii=False)
    if _DRIVE_PATH_RE.search(serialized) or _UNC_PATH_RE.search(serialized):
        return (False, "dlp_filesystem_path_detected")
    return (True, "ok")


def export_approved_lessons_v2(
    host,
    *,
    dest_path: Path | None = None,
    now: float | None = None,
) -> tuple[Path, dict]:
    """Atomically export verified owner lessons, revoked IDs, and enabled scenarios to JSON.

    Returns `(written_path, exported_document)`.
    """
    with host.lock:
        if host.closed:
            raise ValueError("retired")
        profile_path = Path(host.profile.path)
        scope_digest = hashlib.sha256(str(host.profile.scope).encode("utf-8")).hexdigest()
        approved_lessons, revoked_ids = _collect_verified_lessons_and_revoked(host)
        scenarios = [s for s in load_scenarios_v2(profile_path) if s.enabled]

    exported_at = int(time.time() if now is None else now)
    approved_scenarios = [
        {
            "id": sc.id,
            "trigger": sc.trigger,
            "title": sc.title,
            "context": sc.context,
            "steps": list(sc.steps),
            "created_at": sc.created_at,
        }
        for sc in scenarios
    ]
    revoked_id_hashes = [hashlib.sha256(rid.encode("utf-8")).hexdigest() for rid in revoked_ids]

    payload = {
        "schema": APPROVED_LESSONS_SCHEMA,
        "version": LAB_RELEASE_VERSION,
        "scope_digest": scope_digest,
        "exported_at": exported_at,
        "approved_lessons": approved_lessons,
        "revoked_ids": revoked_ids,
        "revoked_id_hashes": revoked_id_hashes,
        "approved_scenarios": approved_scenarios,
    }
    payload_sha256 = compute_payload_sha256_v2(payload)
    document = {**payload, "payload_sha256": payload_sha256}

    ok_dlp, dlp_reason = verify_approved_lessons_export_v2(document)
    if not ok_dlp:
        raise ValueError(f"export_dlp_failed:{dlp_reason}")

    if dest_path is None:
        out_dir = exports_dir(profile_path)
        _check_safe_export_path(profile_path, out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        _check_safe_export_path(profile_path, out_dir)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(exported_at))
        target = out_dir / f"approved-lessons-{stamp}.json"
        if os.path.lexists(target):
            for idx in range(2, 1000):
                cand = out_dir / f"approved-lessons-{stamp}-{idx}.json"
                if not os.path.lexists(cand):
                    target = cand
                    break
    else:
        target = Path(dest_path)
        _check_safe_export_path(profile_path, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        _check_safe_export_path(profile_path, target)

    raw_bytes = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    tmp = target.parent / f".approved-lessons.{os.getpid()}.{time.monotonic_ns()}.tmp"
    try:
        with tmp.open("wb") as fh:
            fh.write(raw_bytes)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return (target, document)
