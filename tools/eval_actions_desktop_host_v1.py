"""Host-only identity and compatibility checks for the accepted Desktop Actions V1.

The original HWA evaluators and the guest profile retain their own results and
authorities. This tool performs no device operation or guest execution.
"""
import ast
import hashlib
import importlib
import inspect
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
ACTIONS = "modules/actions.py"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def assert_git_entry(mode, blob, expected, path):
    require((mode, blob) == (expected["mode"], expected["blob"]), f"GIT_IDENTITY_MISMATCH:{path}")


def assert_physical(raw, expected, path):
    digest = hashlib.sha256(raw).hexdigest()
    if digest == expected["lf_sha256"]:
        return "LF"
    if digest == expected["crlf_sha256"]:
        return "CRLF"
    raise ValueError(f"PHYSICAL_BYTES_MISMATCH:{path}")


def verify_identity(pins):
    newline_counts = {"LF": 0, "CRLF": 0}
    for path, expected in pins.items():
        committed = git("ls-tree", "HEAD", "--", path).decode().split()
        staged = git("ls-files", "--stage", "--", path).decode().split()
        require(len(committed) == 4 and committed[1] == "blob", f"HEAD_ENTRY_MISSING:{path}")
        require(len(staged) == 4 and staged[2] == "0", f"INDEX_ENTRY_MISSING:{path}")
        assert_git_entry(committed[0], committed[2], expected, path)
        assert_git_entry(staged[0], staged[1], expected, path)
        target = ROOT / path
        st = target.lstat()
        require(stat.S_ISREG(st.st_mode) and not getattr(st, "st_file_attributes", 0) & 0x400,
                f"PHYSICAL_PATH_NOT_REGULAR:{path}")
        newline_counts[assert_physical(target.read_bytes(), expected, path)] += 1
    return newline_counts


def negative_controls(contract):
    pins = contract["paths"][ACTIONS]
    raw = (ROOT / ACTIONS).read_bytes()
    old = contract["actions_provenance"]["main"]
    lf = raw.replace(b"\r\n", b"\n")
    subjects = (
        (assert_git_entry, (old["mode"], old["blob"], pins, ACTIONS), "GIT_IDENTITY_MISMATCH"),
        (assert_git_entry, ("100755", pins["blob"], pins, ACTIONS), "GIT_IDENTITY_MISMATCH"),
        (assert_physical, (raw + b"\n# test mutation\n", pins, ACTIONS), "PHYSICAL_BYTES_MISMATCH"),
        (assert_physical, (lf.replace(b"\n", b"\r\n", 1), pins, ACTIONS), "PHYSICAL_BYTES_MISMATCH"),
    )
    for operation, args, expected in subjects:
        try:
            operation(*args)
        except ValueError as exc:
            require(str(exc) == f"{expected}:{ACTIONS}", "WRONG_SUBSTITUTION_RESULT")
        else:
            raise ValueError("SUBSTITUTION_ACCEPTED")
    return len(subjects)


def tests_in(suite):
    for entry in suite:
        if isinstance(entry, unittest.TestSuite):
            yield from tests_in(entry)
        else:
            yield entry


def router_ast_from_historical_expectations(timer):
    node = next(n for n in ast.walk(ast.parse(Path(timer.__file__).read_bytes()))
                if isinstance(n, ast.Assign) and [t.id for t in n.targets if isinstance(t, ast.Name)] ==
                ["expected_methods"])
    pins = ast.literal_eval(node.value)
    router = next(n for n in ast.parse((ROOT / "modules/router.py").read_bytes()).body
                  if isinstance(n, ast.ClassDef) and n.name == "Router")
    methods = {n.name: n for n in router.body if isinstance(n, ast.FunctionDef)}
    require(set(methods) == set(pins) | {"remember_boundary_volume_success"}, "ROUTER_METHOD_SET")
    for name, digest in pins.items():
        data = timer._stable_ast_dump(methods[name]).encode("utf-8")
        require(hashlib.sha256(data).hexdigest() == digest, f"ROUTER_METHOD_MISMATCH:{name}")
    return len(pins)


def verify_legacy_behavior():
    checks = {
        "eval_timer_action_runtime": {
            "test_hwa02a_production_modules_are_byte_identical",
            "test_legacy_actions_timer_service_and_router_methods_are_preserved",
        },
        "eval_volume_action_runtime": {"test_preserved_production_sources"},
    }
    receipt = {}
    for module_name, identity_methods in checks.items():
        module = importlib.import_module(module_name)
        cases = list(tests_in(unittest.defaultTestLoader.loadTestsFromModule(module)))
        identity = {t._testMethodName for t in cases if t._testMethodName in identity_methods
                    and t.__class__.__name__ == "SourceTopologyTests"}
        require(identity == identity_methods, "UNEXPECTED_HISTORICAL_IDENTITY_TEST_SET")
        non_identity = [t for t in cases if t._testMethodName not in identity]
        console = io.StringIO()
        result = unittest.TextTestRunner(stream=console, verbosity=2).run(unittest.TestSuite(non_identity))
        print(console.getvalue(), end="")
        require(result.wasSuccessful() and not result.skipped, f"HOST_BEHAVIOR_FAIL:{module_name}")
        receipt[module_name] = {"tests_run": result.testsRun, "identity_checked_separately": sorted(identity)}
        if module_name == "eval_timer_action_runtime":
            receipt[module_name]["router_method_hashes"] = router_ast_from_historical_expectations(module)
    require(tuple(x["tests_run"] for x in receipt.values()) == (54, 50), "HWA_BEHAVIOR_COUNT_MISMATCH")
    return receipt


def verify_desktop_composition_and_effects():
    import modules.actions as mod
    from modules.action_error import ActionExecutionError

    composition = ast.parse((ROOT / "main.py").read_bytes())
    calls = [node for node in ast.walk(composition) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "Actions"]
    require(len(calls) == 1, "DUPLICATE_ACTIONS_COMPOSITION")
    params = inspect.signature(mod.Actions).parameters
    require(all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in params.values()), "CONSTRUCTOR_NOT_KEYWORD_ONLY")
    require(params["recording_action"].default is None, "RECORDING_NOT_OPTIONAL")
    keywords = {kw.arg: ast.unparse(kw.value) for kw in calls[0].keywords}
    require(set(keywords) == set(params) and keywords["recording_action"] ==
            "desktop.record_command if desktop is not None else None", "RECORDING_WRONG_COMPOSITION")

    call = Mock()
    actions = mod.Actions(audio=None, recording_action=call)
    for mark in (None, False, 1):
        try:
            actions.execute({"intent": "START_AUDIO_RECORDING", "_recording_model": mark})
        except ActionExecutionError as exc:
            require(exc.operation == "recording", "UNEXPECTED_RECORDING_ERROR")
        else:
            raise ValueError("UNAUTHORIZED_RECORDING_ACCEPTED")
    call.assert_not_called()
    actions.execute({"intent": "START_AUDIO_RECORDING", "_recording_model": True})
    call.assert_called_once_with("START_AUDIO_RECORDING")

    with patch.object(mod, "get_app_open_command", return_value=None), patch.object(mod.subprocess, "Popen") as launch:
        try:
            actions._exec_open_app({"app": "fixture_missing"})
        except ActionExecutionError as exc:
            require(exc.error_code == "app_unavailable", "UNEXPECTED_APP_ERROR")
        else:
            raise ValueError("UNSUPPORTED_APP_REPORTED_SUCCESS")
        launch.assert_not_called()
    with patch.object(mod, "get_app_open_command", return_value=("fixture.exe",)), patch.object(
            mod.subprocess, "Popen", side_effect=OSError("test")) as launch:
        try:
            actions._exec_open_app({"app": "fixture"})
        except ActionExecutionError as exc:
            require(exc.error_code == "app_launch_failed", "UNEXPECTED_SPAWN_ERROR")
        else:
            raise ValueError("FAILED_SPAWN_REPORTED_SUCCESS")
        launch.assert_called_once_with(["fixture.exe"])
    return {"composition": "PASS", "recording_authority": "PASS", "open_app_failure": "PASS"}


def main():
    contract = json.loads(Path(__file__).with_name("actions_desktop_host_v1.json").read_bytes())
    require(contract["contract_revision"] == 1, "UNSUPPORTED_CONTRACT_REVISION")
    newline_counts = verify_identity(contract["paths"])
    substituted = negative_controls(contract)
    sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
    desktop_checks = verify_desktop_composition_and_effects()
    receipt = {
        "contract_revision": 1,
        "checkout": git("rev-parse", "HEAD").decode().strip(),
        "git_and_index_entries_verified": len(contract["paths"]),
        "physical_bytes_verified_by_line_ending": newline_counts,
        "substitution_controls_rejected": substituted,
        "behavior": verify_legacy_behavior(),
        "desktop": desktop_checks,
        "guest_execution_authorized": False,
    }
    print("=== DESKTOP HOST CONTRACT V1 ===")
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
