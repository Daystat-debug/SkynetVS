"""Offline developer review utility for exported owner lessons (`sv-approved-lessons-v1`).

Read-only dry-run audit for Architect review:
- Verifies schema (`sv-approved-lessons-v1`), canonical `payload_sha256`, and DLP invariants.
- Excludes all `revoked_ids` (and any lesson matching `revoked_id_hashes`).
- Checks phrases against `_SHIELD_NEGATION_RE`, `skynet.search.protected`, and duplicates
  in `verification/nlu_v2_corpus.json`.
- NEVER modifies `verification/nlu_v2_corpus.json` or `src/skynet/nlu/weights_v2.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skynet import search as skynet_search
from skynet.nlu.lesson_export_v2 import (
    APPROVED_LESSONS_SCHEMA,
    verify_approved_lessons_export_v2,
)
from skynet.nlu.morphology import _SHIELD_NEGATION_RE


def _norm_phrase(text: str) -> str:
    return " ".join(str(text or "").lower().replace("ё", "е").split()).strip()


def _load_corpus_phrases(corpus_path: Path) -> set[str]:
    doc = json.loads(corpus_path.read_text(encoding="utf-8"))
    phrases: set[str] = set()
    for row in doc.get("intents", ()):
        for ex in row.get("examples", ()):
            norm = _norm_phrase(ex)
            if norm:
                phrases.add(norm)
    return phrases


def review_export_file(
    export_path: Path,
    *,
    corpus_path: Path | None = None,
) -> dict:
    """Audit an exported approved-lessons JSON file without modifying any repository files."""
    exp_path = Path(export_path)
    if not exp_path.is_file():
        raise FileNotFoundError(f"Export file not found: {exp_path}")
    corp_path = Path(corpus_path) if corpus_path is not None else (ROOT / "verification" / "nlu_v2_corpus.json")
    if not corp_path.is_file():
        raise FileNotFoundError(f"Corpus file not found: {corp_path}")

    doc = json.loads(exp_path.read_text(encoding="utf-8"))
    ok, reason = verify_approved_lessons_export_v2(doc)
    if not ok:
        raise ValueError(f"Export verification failed: {reason}")

    corpus_phrases = _load_corpus_phrases(corp_path)
    revoked_ids = {str(r) for r in doc.get("revoked_ids", ()) if isinstance(r, str)}
    revoked_hashes = {str(h) for h in doc.get("revoked_id_hashes", ()) if isinstance(h, str)}
    for rid in revoked_ids:
        revoked_hashes.add(hashlib.sha256(rid.encode("utf-8")).hexdigest())

    candidates: list[dict] = []
    rejected_revoked: list[dict] = []
    rejected_shield: list[dict] = []
    rejected_duplicate: list[dict] = []
    rejected_unverified: list[dict] = []

    seen_candidates: set[tuple[str, str]] = set()
    for row in doc.get("approved_lessons", ()):
        if not isinstance(row, dict):
            continue
        lid = str(row.get("id") or "")
        lid_hash = hashlib.sha256(lid.encode("utf-8")).hexdigest() if lid else ""
        name = _norm_phrase(str(row.get("name") or ""))
        kind = str(row.get("kind") or "")
        context = str(row.get("context") or "")
        mapped_cls = str(row.get("mapped_nlu_v2_class") or "")
        prov_ok = row.get("provenance_verified") is True

        summary_item = {
            "id": lid,
            "kind": kind,
            "context": context,
            "name": name,
            "value": str(row.get("value") or ""),
            "mapped_nlu_v2_class": mapped_cls,
        }
        if not prov_ok:
            rejected_unverified.append(summary_item)
            continue
        if lid in revoked_ids or (lid_hash and lid_hash in revoked_hashes):
            rejected_revoked.append(summary_item)
            continue
        if not name or _SHIELD_NEGATION_RE.search(name) or skynet_search.protected(name):
            rejected_shield.append(summary_item)
            continue
        if name in corpus_phrases or (mapped_cls, name) in seen_candidates:
            rejected_duplicate.append(summary_item)
            continue
        seen_candidates.add((mapped_cls, name))
        candidates.append(summary_item)

    scenarios = list(doc.get("approved_scenarios", ()))
    return {
        "ok": True,
        "schema": APPROVED_LESSONS_SCHEMA,
        "version": doc.get("version"),
        "scope_digest": doc.get("scope_digest"),
        "exported_at": doc.get("exported_at"),
        "payload_sha256": doc.get("payload_sha256"),
        "counts": {
            "exported_lessons": len(doc.get("approved_lessons", ())),
            "revoked_ids": len(revoked_ids),
            "exported_scenarios": len(scenarios),
            "candidates": len(candidates),
            "rejected_revoked": len(rejected_revoked),
            "rejected_shield": len(rejected_shield),
            "rejected_duplicate": len(rejected_duplicate),
            "rejected_unverified": len(rejected_unverified),
        },
        "candidates": candidates,
        "rejected_revoked": rejected_revoked,
        "rejected_shield": rejected_shield,
        "rejected_duplicate": rejected_duplicate,
        "rejected_unverified": rejected_unverified,
        "approved_scenarios": scenarios,
        "weights_modified": False,
    }


def _format_human_report(report: dict) -> str:
    c = report["counts"]
    lines = [
        f"=== Ревизия экспорта уроков ({report['schema']}) ===",
        f"Версия: {report['version']} · SHA-256: {report['payload_sha256'][:16]}… (подлинность OK)",
        f"Scope digest: {str(report['scope_digest'])[:16]}… · Веса NLU v2 не изменялись.",
        f"Экспортировано уроков: {c['exported_lessons']} · Отозвано ID: {c['revoked_ids']} · Сценариев: {c['exported_scenarios']}",
        f"Кандидаты для ревью Архитектора: {c['candidates']} "
        f"(исключено: отзыв={c['rejected_revoked']}, щит={c['rejected_shield']}, дубли={c['rejected_duplicate']})",
    ]
    if report["candidates"]:
        lines.append("Кандидаты:")
        for item in report["candidates"]:
            lines.append(
                f"  - [{item['mapped_nlu_v2_class']}] ({item['kind']}/{item['context']}) «{item['name']}»"
            )
    else:
        lines.append("Новых кандидатов нет.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dry-run Architect review utility for sv-approved-lessons-v1 JSON exports."
    )
    parser.add_argument("export_json", type=Path, help="Path to approved-lessons-*.json")
    parser.add_argument(
        "--corpus",
        type=Path,
        default=ROOT / "verification" / "nlu_v2_corpus.json",
        help="Path to verification/nlu_v2_corpus.json for duplicate checking",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON report")
    args = parser.parse_args(argv)

    try:
        report = review_export_file(args.export_json, corpus_path=args.corpus)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_format_human_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
