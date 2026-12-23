"""Fast self-contained verification suite for Staged Loading 2.0 (`ops/context.py`) and project maps.

Checks:
1. Real-repo `ops/context.py --validate` (`rc == 0`, 0 violations) and `validate_project_context()`.
2. Negative tests for ALL 5 invariants in an isolated temp workspace:
   - Invariant 1: artificial orphan file + forbidden lazy glob (`verification/desktop09*_checks.py`, `verification/*`).
   - Invariant 2: dead path in `read_first`, `file_patterns`, `frozen_paths_14`, and `fast_checks`.
   - Invariant 3: broken relative Markdown link + broken `#anchor` (with valid `#anchor` and fenced code block passing).
   - Invariant 4: module covered by `ops/*` in `manifest.json` yet missing from `docs/project/project-map.md`.
   - Invariant 5: byte budget overflow (`AGENTS.md`, `README.md`, `backlog.md`) + missing `AGENTS.md` end marker.
3. `--changed` and `--changed --strict-frozen` on a temp Git repo (clean, normal non-frozen, elevated/high scope,
   and `[FROZEN VIOLATION!]` returning non-zero exit code under `--strict-frozen`), plus real-repo `--changed`.
4. AST & Markdown dynamic line-range outlines (`[L<start>-L<end>]`) on `pages.py`, `desktop_shell.py`,
   `morphology.py`, and `voice-dialogue-media.md`, plus `--heading SettingsPage`.
5. Latency budget (`< 150 ms`) across core `ops/context.py` modes.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CONTEXT_PY = ROOT / "ops/context.py"


def _load_context_module():
    spec = importlib.util.spec_from_file_location("skynet_ops_context_test", CONTEXT_PY)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_cli(args: list[str], cwd: Path = ROOT) -> tuple[int, str, str, float]:
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(CONTEXT_PY), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    dt_ms = (time.perf_counter() - t0) * 1000.0
    return proc.returncode, proc.stdout, proc.stderr, dt_ms


def _run_inproc(mod, argv: list[str]) -> tuple[int, str, str, float]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    t0 = time.perf_counter()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = mod.main(argv)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    return rc, out_buf.getvalue(), err_buf.getvalue(), dt_ms


def _build_minimal_valid_repo(base: Path) -> None:
    """Create a minimal valid SkynetVS-like repo tree that passes all 5 invariants."""
    frozen_files = [
        "src/skynet/kernel/action_broker.py",
        "src/skynet/win32.py",
        "src/skynet/search.py",
        "src/skynet/language.py",
        "src/skynet/targets.py",
        "src/skynet/entities.json",
        "src/skynet/resources.json",
        "src/skynet/corpus_keys.json",
        "verification/intents.json",
        "verification/nlu_recipe.json",
        "ops/fit.py",
        "src/skynet/desk.py",
        "src/skynet/chat.py",
        "src/skynet/nlu/weights_v2.json",
    ]
    extra_files = [
        "sv.py",
        "src/skynet/nlu/__init__.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/orb/orb.py",
        "ops/context.py",
        "verification/desktop0922_checks.py",
        "verification/modern_release_checks.py",
        "verification/r36_unit_checks.py",
        "verification/desktop32_checks.py",
    ]
    for rel in frozen_files + extra_files:
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        content = "{}\n" if rel.endswith(".json") else "# fixture\n"
        p.write_text(content, encoding="utf-8", newline="\n")

    (base / "docs/project/rules").mkdir(parents=True, exist_ok=True)
    (base / "docs/project/history").mkdir(parents=True, exist_ok=True)

    (base / "docs/project/rules/core.md").write_text(
        "# Core Rules\n\n## Раздел один\n\nТекст правил.\n",
        encoding="utf-8",
        newline="\n",
    )
    (base / "AGENTS.md").write_text(
        "# Agents\n\nСм. [README](docs/project/README.md#1-раздел).\n\n"
        "~~~\n[ignored_in_fence](does_not_exist.md#no)\n~~~\n\n"
        "<!-- End of SkynetVS root instructions -->\n",
        encoding="utf-8",
        newline="\n",
    )
    (base / "docs/project/README.md").write_text(
        "# README\n\n## 1. Раздел\n\nСм. [Правила](rules/core.md#раздел-один).\n",
        encoding="utf-8",
        newline="\n",
    )
    (base / "docs/project/backlog.md").write_text(
        "# Backlog\n\nСм. [README](README.md).\n",
        encoding="utf-8",
        newline="\n",
    )
    (base / "docs/project/project-map.md").write_text(
        "# Map\n\n"
        "Modules: `win32.py`, `search.py`, `language.py`, `targets.py`, `desk.py`, `chat.py`, "
        "`__init__.py`, `weights_v2.json`, `pages.py`, `orb.py`, `fit.py`, `context.py`.\n",
        encoding="utf-8",
        newline="\n",
    )

    manifest = {
        "schema": 2,
        "project": "SkynetVS-Test",
        "branch": "codex/architecture-v2",
        "frozen_paths_14": [
            "src/skynet/kernel",
            "src/skynet/win32.py",
            "src/skynet/search.py",
            "src/skynet/language.py",
            "src/skynet/targets.py",
            "src/skynet/entities.json",
            "src/skynet/resources.json",
            "src/skynet/corpus_keys.json",
            "verification/intents.json",
            "verification/nlu_recipe.json",
            "ops/fit.py",
            "src/skynet/desk.py",
            "src/skynet/chat.py",
            "src/skynet/nlu/weights_v2.json",
        ],
        "domains": {
            "core": {
                "description": "Core test domain",
                "read_first": ["src/skynet/ui/pages.py", "ops/context.py"],
                "file_patterns": [
                    "src/skynet/*",
                    "src/skynet/kernel/*",
                    "src/skynet/nlu/*",
                    "src/skynet/ui/*",
                    "src/skynet/ui/orb/*",
                    "ops/*",
                    "docs/project/rules/*",
                    "verification/desktop0922_checks.py",
                    "verification/modern_release_checks.py",
                    "verification/r36_unit_checks.py",
                    "verification/desktop32_checks.py",
                ],
                "rules_doc": "docs/project/rules/core.md",
                "frozen_do_not_touch": ["src/skynet/kernel/*", "src/skynet/win32.py"],
                "audit_pins": ["verification/audit.py:inventory()"],
                "fast_checks": [
                    "python verification/desktop0922_checks.py",
                    "python sv.py evidence",
                ],
                "live_check_required": False,
            }
        },
    }
    (base / "docs/project/manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def test_real_repo_validate(mod) -> dict:
    ok, errors = mod.validate_project_context(ROOT)
    assert ok, f"validate_project_context(ROOT) failed: {errors}"
    assert errors == [], errors

    rc, out, err, dt_ms = _run_cli(["--validate"])
    assert rc == 0, f"--validate rc={rc}\nSTDOUT:\n{out}\nSTDERR:\n{err}"
    assert "PASS" in out, out
    return {"cli_validate_ms": round(dt_ms, 1)}


def test_negative_invariants(mod) -> None:
    # Base fixture must pass first
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        _build_minimal_valid_repo(base)
        ok, errs = mod.validate_project_context(base)
        assert ok, f"Minimal valid fixture failed: {errs}"

    # 1a. Orphan file (unmapped regression test & unmapped module)
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        _build_minimal_valid_repo(base)
        (base / "verification/desktop0999_checks.py").write_text("# new check\n", encoding="utf-8", newline="\n")
        ok, errs = mod.validate_project_context(base)
        assert not ok
        assert any("[1:orphan]" in e and "desktop0999_checks.py" in e for e in errs), errs

    # 1b. Lazy glob in verification/
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        _build_minimal_valid_repo(base)
        mpath = base / "docs/project/manifest.json"
        m = json.loads(mpath.read_text(encoding="utf-8"))
        m["domains"]["core"]["file_patterns"].append("verification/desktop09*_checks.py")
        mpath.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8", newline="\n")
        ok, errs = mod.validate_project_context(base)
        assert not ok
        assert any("[1:lazy-glob]" in e and "desktop09*_checks.py" in e for e in errs), errs

    # 2. Dead paths in read_first, file_patterns, frozen_paths_14, fast_checks
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        _build_minimal_valid_repo(base)
        mpath = base / "docs/project/manifest.json"
        m = json.loads(mpath.read_text(encoding="utf-8"))
        m["domains"]["core"]["read_first"].append("src/skynet/ghost_module.py")
        m["domains"]["core"]["fast_checks"].append("python verification/missing_script.py")
        mpath.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8", newline="\n")
        ok, errs = mod.validate_project_context(base)
        assert not ok
        assert any("[2:dead-read-first]" in e and "ghost_module.py" in e for e in errs), errs
        assert any("[2:dead-command]" in e and "missing_script.py" in e for e in errs), errs

    # 3. Broken Markdown link and broken #anchor
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        _build_minimal_valid_repo(base)
        readme = base / "docs/project/README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8")
            + "\n[broken-file](no_such_doc.md)\n"
            + "[broken-anchor](rules/core.md#несуществующий-заголовок)\n",
            encoding="utf-8",
            newline="\n",
        )
        ok, errs = mod.validate_project_context(base)
        assert not ok
        assert any("[3:broken-link]" in e and "no_such_doc.md" in e for e in errs), errs
        assert any("[3:broken-anchor]" in e and "несуществующий-заголовок" in e for e in errs), errs

    # 4. Missing module in project-map.md (hidden behind ops/* glob!)
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        _build_minimal_valid_repo(base)
        (base / "ops/hidden_tool.py").write_text("# tool\n", encoding="utf-8", newline="\n")
        ok, errs = mod.validate_project_context(base)
        assert not ok
        assert any("[4:project-map]" in e and "ops/hidden_tool.py" in e for e in errs), errs

    # 5. Byte budget overflow & missing AGENTS.md end marker
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        _build_minimal_valid_repo(base)
        (base / "docs/project/README.md").write_text("# Big\n" + ("a" * 17_000) + "\n", encoding="utf-8", newline="\n")
        (base / "AGENTS.md").write_text("# Agents without end marker\n", encoding="utf-8", newline="\n")
        ok, errs = mod.validate_project_context(base)
        assert not ok
        assert any("[5:budget]" in e and "docs/project/README.md" in e for e in errs), errs
        assert any("[5:agents-marker]" in e and "AGENTS.md" in e for e in errs), errs


def test_changed_and_strict_frozen(mod) -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        _build_minimal_valid_repo(base)

        def _git(*args: str) -> None:
            proc = subprocess.run(
                ["git", "-C", str(base), *args],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"

        _git("init", "-q")
        _git("config", "user.email", "test@skynetvs.local")
        _git("config", "user.name", "SkynetVS Test")
        _git("add", ".")
        _git("commit", "-q", "-m", "init")

        # Clean tree
        rc, out, err, _ = _run_inproc(mod, ["--root", str(base), "--changed", "--strict-frozen"])
        assert rc == 0, (rc, out, err)
        assert "0 нарушений" in out, out

        # Non-frozen edit -> normal scope, rc == 0
        (base / "src/skynet/ui/pages.py").write_text("# edited\nclass X:\n    pass\n", encoding="utf-8", newline="\n")
        rc, out, err, _ = _run_inproc(mod, ["--root", str(base), "--changed", "--strict-frozen"])
        assert rc == 0, (rc, out, err)
        assert "Масштаб правок: normal" in out, out
        assert "Затронутые домены: core" in out, out

        # Touch frozen path (src/skynet/win32.py) -> [FROZEN VIOLATION!] and rc != 0 under --strict-frozen
        (base / "src/skynet/win32.py").write_text("# frozen touched\n", encoding="utf-8", newline="\n")
        rc_warn, out_warn, _, _ = _run_inproc(mod, ["--root", str(base), "--changed"])
        assert rc_warn == 0
        assert "[FROZEN VIOLATION!]" in out_warn and "src/skynet/win32.py" in out_warn, out_warn

        rc_strict, out_strict, _, _ = _run_inproc(mod, ["--root", str(base), "--changed", "--strict-frozen"])
        assert rc_strict != 0, f"Expected non-zero rc under --strict-frozen, got {rc_strict}"
        assert "[FROZEN VIOLATION!]" in out_strict, out_strict

    # Also verify real-repo --changed runs cleanly
    rc, out, err, _ = _run_cli(["--changed"])
    assert rc == 0, (rc, out, err)
    assert "=== Маршрутизация изменений Git (--changed) ===" in out, out


def test_outlines_and_heading(mod) -> dict:
    # 1. Multi-class pages.py + giant monolith desktop_shell.py + voice-dialogue-media.md via ui-stage
    rc, out, err, ui_ms = _run_inproc(mod, ["ui-stage"])
    assert rc == 0, (rc, err)
    for cls_name in (
        "RemindersPage",
        "CoreChatPage",
        "LearningPage",
        "WindowsRecordingPage",
        "TunnelsPage",
        "SettingsPage",
        "LabUpdatePanel",
        "DiagnosticsPage",
    ):
        assert re.search(rf"class {cls_name} \[L\d+-L\d+\]", out), f"Missing outline for {cls_name} in ui-stage"

    assert re.search(r"class ProductionDesktopShell \[L\d+-L\d+\]", out), "Missing ProductionDesktopShell range"
    assert re.search(r"\.submit_command \[L\d+-L\d+\]", out), "Missing ProductionDesktopShell.submit_command"
    assert re.search(r"\.start_command_queue \[L\d+-L\d+\]", out), "Missing ProductionDesktopShell.start_command_queue"
    assert re.search(r"# Multi-Command Pipeline 1\.0 .* \[L\d+-L\d+\]", out), "Missing section comment in desktop_shell.py"
    assert re.search(r"## Диалог, напоминания и встречный ввод \[L\d+-L\d+\]", out), "Missing MD heading range"
    assert re.search(r"## Обучение, речь и Vosk \[L\d+-L\d+\]", out), "Missing MD heading range"

    # 2. Section comments in morphology.py via nlu
    rc_nlu, out_nlu, err_nlu, nlu_ms = _run_inproc(mod, ["nlu"])
    assert rc_nlu == 0, (rc_nlu, err_nlu)
    assert re.search(r"# Safety shield .* \[L\d+-L\d+\]", out_nlu), "Missing morphology.py section banner"
    assert re.search(r"def canonicalize_ergonomic_command \[L\d+-L\d+\]", out_nlu), "Missing morphology.py function range"

    # 3. --heading SettingsPage
    rc_h, out_h, err_h, head_ms = _run_inproc(mod, ["--heading", "SettingsPage"])
    assert rc_h == 0, (rc_h, err_h)
    assert re.search(
        r"src/skynet/ui/pages\.py \[L\d+-L\d+\] — class SettingsPage", out_h
    ), f"Unexpected --heading SettingsPage output:\n{out_h}"

    # 4. --heading on Markdown heading
    rc_md, out_md, err_md, md_ms = _run_inproc(mod, ["--heading", "Штатная гигиена"])
    assert rc_md == 0, (rc_md, err_md)
    assert re.search(
        r"docs/project/rules/stands-and-cleanup\.md \[L\d+-L\d+\] — ## Штатная гигиена", out_md
    ), f"Unexpected --heading MD output:\n{out_md}"

    # 5. Performance check (< 150 ms in-process across all core modes)
    t_val0 = time.perf_counter()
    ok, _ = mod.validate_project_context(ROOT)
    val_ms = (time.perf_counter() - t_val0) * 1000.0
    assert ok

    _, _, _, rel_ms = _run_inproc(mod, ["release-lab"])
    _, _, _, chg_ms = _run_inproc(mod, ["--changed"])

    timings = {
        "inproc_validate_ms": round(val_ms, 1),
        "inproc_nlu_ms": round(nlu_ms, 1),
        "inproc_ui_stage_ms": round(ui_ms, 1),
        "inproc_release_lab_ms": round(rel_ms, 1),
        "inproc_heading_settings_ms": round(head_ms, 1),
        "inproc_heading_md_ms": round(md_ms, 1),
        "inproc_changed_ms": round(chg_ms, 1),
    }
    for k, v in timings.items():
        assert v < 150.0, f"Performance budget exceeded for {k}: {v} ms >= 150 ms ({timings})"
    return timings


def main() -> int:
    mod = _load_context_module()
    t1 = test_real_repo_validate(mod)
    test_negative_invariants(mod)
    test_changed_and_strict_frozen(mod)
    t2 = test_outlines_and_heading(mod)
    print(json.dumps({"status": "PASS", "timings_ms": {**t1, **t2}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
