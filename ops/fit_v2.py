r"""Reproducible trainer & exporter for SkynetVS NLU v2 (`sv-nlu-v2`).

Trains hybrid TF-IDF (word unigrams + bigrams + RU pseudo-stems + char_wb 3..5)
+ LinearSVC(class_weight="balanced", random_state=42) + CalibratedClassifierCV(sigmoid, cv=3)
on `verification/nlu_v2_corpus.json` (NEVER touches `verification/intents.json`).

Exports:
- C:\Project\SkynetVS\models\own\nlu-v2\<sha256>\weights_v2.json
- C:\Project\SkynetVS\models\registry\train-v2-<sha256>.json
- src/skynet/nlu/weights_v2.json (byte-identical copy for runtime & PyInstaller EXE)
- docs/desktop/evidence/nlu-v2-training.json (training passport + 3-fold CV metrics)
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time
from typing import Any

import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "ops"), str(ROOT / "src")]

from skynet.assets import sha as file_sha
from skynet.nlu.model_v2 import (
    MIN_CONFIDENCE,
    MIN_MARGIN,
    NLUv2Classifier,
    extract_features_v2,
)
from vault import REGISTRY, STORE, add as vault_add, freeze


DEFAULT_CORPUS = ROOT / "verification" / "nlu_v2_corpus.json"
DEFAULT_SRC_WEIGHTS = ROOT / "src" / "skynet" / "nlu" / "weights_v2.json"
DEFAULT_EVIDENCE = ROOT / "docs" / "desktop" / "evidence" / "nlu-v2-training.json"


def load_corpus_v2(path: Path) -> tuple[list[str], list[str], dict[str, int]]:
    if not path.is_file():
        raise FileNotFoundError(f"Corpus not found: {path}")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema") != "sv-nlu-v2-corpus":
        raise ValueError(f"Unexpected corpus schema: {doc.get('schema')}")
    rows = doc.get("intents") or []
    X: list[str] = []
    y: list[str] = []
    seen_text_to_label: dict[str, str] = {}
    counts: dict[str, int] = {}

    for row in rows:
        label = str(row.get("intent") or "").strip().upper()
        examples = row.get("examples") or []
        if not label or not isinstance(examples, list):
            continue
        for ex in examples:
            s = " ".join(str(ex or "").lower().replace("ё", "е").split()).strip()
            if not s:
                continue
            prev = seen_text_to_label.get(s)
            if prev is not None:
                if prev != label:
                    raise ValueError(f"Conflicting duplicate example {s!r}: {prev} vs {label}")
                continue
            seen_text_to_label[s] = label
            X.append(s)
            y.append(label)
            counts[label] = counts.get(label, 0) + 1

    if len(X) < 2200:
        raise ValueError(f"Corpus too small: {len(X)} < 2200")
    if counts.get("OUT_OF_DOMAIN", 0) < 350:
        raise ValueError(f"OUT_OF_DOMAIN too small: {counts.get('OUT_OF_DOMAIN', 0)} < 350")
    return X, y, counts


def build_pipeline(*, min_df: int = 2) -> Pipeline:
    vec = TfidfVectorizer(
        analyzer=extract_features_v2,
        lowercase=False,
        min_df=min_df,
        norm="l2",
        smooth_idf=True,
        sublinear_tf=False,
    )
    base = LinearSVC(class_weight="balanced", random_state=42)
    clf = CalibratedClassifierCV(base, method="sigmoid", cv=3)
    return Pipeline(steps=[("tfidf", vec), ("clf", clf)])


def export_pipeline_json(
    pipeline: Pipeline,
    *,
    decimals: int = 6,
    prune_abs: float = 1e-6,
) -> bytes:
    vec = pipeline.steps[0][1]
    clf = pipeline.steps[1][1]
    classes = [str(c) for c in pipeline.classes_]
    feat_names = vec.get_feature_names_out().tolist()
    idfs = vec.idf_.tolist()
    features = [[name, round(float(idf), decimals)] for name, idf in zip(feat_names, idfs)]

    folds = []
    for cal_clf in clf.calibrated_classifiers_:
        est = cal_clf.estimator
        fold_rows = []
        for b, cal, w_vec in zip(est.intercept_, cal_clf.calibrators, est.coef_):
            sparse_w = []
            for fi, wt in enumerate(w_vec.tolist()):
                if abs(wt) >= prune_abs:
                    rw = round(float(wt), decimals)
                    if rw != 0.0:
                        sparse_w.append([fi, rw])
            fold_rows.append([
                round(float(b), decimals),
                round(float(cal.a_), decimals),
                round(float(cal.b_), decimals),
                sparse_w,
            ])
        folds.append(fold_rows)

    doc = {
        "format": "sv-nlu-v2",
        "version": "0.9.17",
        "classes": classes,
        "features": features,
        "folds": folds,
    }
    return (json.dumps(doc, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def evaluate_3fold_cv(X: list[str], y: list[str], *, min_df: int = 2) -> dict[str, Any]:
    skf = StratifiedKFold(n_splits=3, shuffle=True, random_state=42)
    y_true_all: list[str] = []
    y_pred_all: list[str] = []
    ood_total = 0
    ood_fp_gated = 0
    in_domain_total = 0
    in_domain_gated_ok = 0

    for train_idx, test_idx in skf.split(X, y):
        X_tr = [X[i] for i in train_idx]
        y_tr = [y[i] for i in train_idx]
        X_te = [X[i] for i in test_idx]
        y_te = [y[i] for i in test_idx]

        pipe = build_pipeline(min_df=min_df)
        pipe.fit(X_tr, y_tr)
        proba = pipe.predict_proba(X_te)
        classes = list(pipe.classes_)

        for true_lbl, row_p in zip(y_te, proba):
            order = sorted(range(len(classes)), key=lambda i: -float(row_p[i]))
            pred1 = classes[order[0]]
            p1 = float(row_p[order[0]])
            p2 = float(row_p[order[1]])
            margin = p1 - p2

            y_true_all.append(true_lbl)
            y_pred_all.append(pred1)

            accepted = pred1 != "OUT_OF_DOMAIN" and p1 >= MIN_CONFIDENCE and margin >= MIN_MARGIN
            if true_lbl == "OUT_OF_DOMAIN":
                ood_total += 1
                if accepted:
                    ood_fp_gated += 1
            else:
                in_domain_total += 1
                if accepted and pred1 == true_lbl:
                    in_domain_gated_ok += 1

    acc = float(accuracy_score(y_true_all, y_pred_all))
    macro_f1 = float(f1_score(y_true_all, y_pred_all, average="macro"))
    return {
        "folds": 3,
        "cv3_accuracy": round(acc, 5),
        "cv3_macro_f1": round(macro_f1, 5),
        "ood_total": ood_total,
        "ood_gated_false_positives": ood_fp_gated,
        "ood_false_positive_rate": round(ood_fp_gated / max(1, ood_total), 5),
        "in_domain_total": in_domain_total,
        "in_domain_gated_correct": in_domain_gated_ok,
        "in_domain_gated_recall": round(in_domain_gated_ok / max(1, in_domain_total), 5),
    }


def train_and_export(
    corpus_path: Path = DEFAULT_CORPUS,
    *,
    src_weights_path: Path = DEFAULT_SRC_WEIGHTS,
    evidence_path: Path = DEFAULT_EVIDENCE,
    register_store: bool = True,
    min_df: int = 2,
    decimals: int = 6,
    prune_abs: float = 1e-6,
) -> dict[str, Any]:
    X, y, counts = load_corpus_v2(corpus_path)

    t0 = time.perf_counter()
    cv_metrics = evaluate_3fold_cv(X, y, min_df=min_df)

    # Train twice to prove 100% deterministic SHA-256 reproducibility!
    pipe1 = build_pipeline(min_df=min_df)
    pipe1.fit(X, y)
    raw1 = export_pipeline_json(pipe1, decimals=decimals, prune_abs=prune_abs)
    sha1 = hashlib.sha256(raw1).hexdigest()

    pipe2 = build_pipeline(min_df=min_df)
    pipe2.fit(X, y)
    raw2 = export_pipeline_json(pipe2, decimals=decimals, prune_abs=prune_abs)
    sha2 = hashlib.sha256(raw2).hexdigest()
    if sha1 != sha2 or raw1 != raw2:
        raise RuntimeError(f"Non-deterministic export: {sha1} != {sha2}")

    # Verify numerical parity vs sklearn.predict_proba AND measure CPU inference latency!
    model = NLUv2Classifier(raw1)
    proba = pipe1.predict_proba(X)
    max_abs_err = 0.0
    fit_top1 = 0
    latencies_ms: list[float] = []
    for text, true_lbl, sk_p in zip(X, y, proba):
        ts = time.perf_counter()
        ranked = model.rank(text)
        latencies_ms.append((time.perf_counter() - ts) * 1000.0)
        if ranked and ranked[0][0] == true_lbl:
            fit_top1 += 1
        r_map = dict(ranked)
        for cls_name, sv in zip(model.labels, sk_p):
            err = abs(float(sv) - float(r_map.get(cls_name, 0.0)))
            if err > max_abs_err:
                max_abs_err = err

    if max_abs_err >= 1e-5:
        raise RuntimeError(f"Export max_abs_error too high: {max_abs_err:.3e} >= 1e-5")

    lat_sorted = sorted(latencies_ms)
    p50_ms = lat_sorted[len(lat_sorted) // 2]
    p95_ms = lat_sorted[min(len(lat_sorted) - 1, int(len(lat_sorted) * 0.95))]
    avg_ms = statistics.mean(latencies_ms)

    # Write byte-identical runtime weights into src/skynet/nlu/weights_v2.json
    src_weights_path.parent.mkdir(parents=True, exist_ok=True)
    src_weights_path.write_bytes(raw1)
    if hashlib.sha256(src_weights_path.read_bytes()).hexdigest() != sha1:
        raise RuntimeError("src weights SHA mismatch")

    dest_rel = f"own/nlu-v2/{sha1}/weights_v2.json"
    registry_rel = f"registry/train-v2-{sha1}.json"
    elapsed_s = round(time.perf_counter() - t0, 2)

    passport: dict[str, Any] = {
        "group": "own",
        "path": dest_rel,
        "src_copy": "src/skynet/nlu/weights_v2.json",
        "sha256": sha1,
        "version": sha1[:16],
        "format": "sv-nlu-v2",
        "role": "NLU",
        "status": "ergonomic_v2",
        "source": "fit_v2 from open nlu_v2_corpus",
        "training": "ops/fit_v2.py",
        "sklearn": sklearn.__version__,
        "corpus": file_sha(corpus_path),
        "trainer": file_sha(ROOT / "ops" / "fit_v2.py"),
        "examples": len(X),
        "classes": len(counts),
        "ood_examples": counts.get("OUT_OF_DOMAIN", 0),
        "feature_count": len(model.features),
        "weights_bytes": len(raw1),
        "min_df": min_df,
        "decimals": decimals,
        "prune_abs": prune_abs,
        "fit_top1": fit_top1,
        "fit_accuracy": round(fit_top1 / len(X), 5),
        "export_max_abs_error": float(f"{max_abs_err:.3e}"),
        "reproducible_sha256": True,
        "thresholds": {"min_confidence": MIN_CONFIDENCE, "min_margin": MIN_MARGIN},
        "cv3": cv_metrics,
        "inference_latency_ms": {
            "avg": round(avg_ms, 4),
            "p50": round(p50_ms, 4),
            "p95": round(p95_ms, 4),
        },
        "elapsed_s": elapsed_s,
    }

    if register_store:
        vault_add(STORE / dest_rel, raw1)
        vault_add(REGISTRY / f"train-v2-{sha1}.json", freeze(passport))
        passport["registry_manifest"] = registry_rel

    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_bytes(freeze(passport))
    return passport


def main() -> int:
    parser = argparse.ArgumentParser(description="Train and export SkynetVS NLU v2 model (sv-nlu-v2)")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--min-df", type=int, default=2)
    parser.add_argument("--decimals", type=int, default=6)
    parser.add_argument("--prune-abs", type=float, default=1e-6)
    parser.add_argument("--no-register", action="store_true")
    args = parser.parse_args()

    passport = train_and_export(
        args.corpus,
        register_store=not args.no_register,
        min_df=args.min_df,
        decimals=args.decimals,
        prune_abs=args.prune_abs,
    )
    print(json.dumps(passport, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
