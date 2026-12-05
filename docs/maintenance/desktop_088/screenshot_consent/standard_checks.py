"""Run project evaluations in an isolated source checkout with the candidate model."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

CHECKS = (
    "eval_nlu", "eval_command_decision", "eval_command_understanding",
    "eval_command_processor", "eval_command_runtime", "eval_nlu_risk_guard",
    "eval_tts_settings", "eval_speech_io", "test_desktop_spoken_commands",
    "eval_runtime_architecture_audit", "eval_stt_lifecycle", "eval_stt_diagnostics",
    "eval_stt_health_runtime",
)

if __name__ == "__main__":
    src, baseline, output = map(Path, sys.argv[1:])
    output.mkdir(exist_ok=True)
    results = {}
    for checkout, prefix, modules in [(src, "", CHECKS), (baseline, "baseline_", ("eval_nlu_risk_guard",))]:
        tree = subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=checkout,text=True).strip()
        model_hash = hashlib.sha256((checkout/"models/nlu_intent.joblib").read_bytes()).hexdigest()
        assert model_hash == "4f02349ec86c5095494984c423aa89889a32334039c185f43972af04f9dc8f9e"
        for module in modules:
            result = subprocess.run([sys.executable, "-X", "utf8", "-B", "-m", "tools." + module],
                                    cwd=checkout, capture_output=True, timeout=150)
            key = prefix + module
            log = result.stdout + result.stderr
            (output/(key + ".log")).write_bytes(log)
            results[key] = dict(tree=tree, code=result.returncode, log_sha256=hashlib.sha256(log).hexdigest())
    (output/"results.json").write_text(json.dumps(results, indent=2), "utf8")
    print(json.dumps({key:r["code"] for key,r in results.items()}, indent=2))
    sys.exit(int(any(r["code"] for r in results.values())))
