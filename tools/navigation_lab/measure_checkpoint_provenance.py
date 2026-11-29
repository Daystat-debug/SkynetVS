"""Repeat the original public handoff A, with only the checkpoint card changed."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_checkpoint as pilot


BASE = "1542a6439eeb5bd868d594a86c0a04d5f90297c0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("record", "verify"))
    parser.add_argument("--first", action="store_true", help="First rendering, with a separate owner-reference line")
    args = parser.parse_args()
    record = args.mode == "record"
    artifact = "provenance_measurements.json" if args.first else "provenance_joined.json"
    saved = {} if record else pilot.read(artifact)
    candidate = pilot.git("rev-parse", "HEAD").decode().strip() if record else saved["candidate"]
    question = pilot.cases(BASE)["A"]
    result = {"baseline": BASE, "candidate": candidate, "question": question, "runs": {}}
    with tempfile.TemporaryDirectory(prefix="checkpoint-attribution-") as temp:
        root = Path(temp)
        for label, revision in (("before", BASE), ("after", candidate)):
            path = root / (label + ".py")
            path.write_bytes(pilot.blob(revision, pilot.NAV))
        for index in range(6 if record else 1):
            for label in (("before", "after") if index % 2 == 0 else ("after", "before")):
                revision = BASE if label == "before" else candidate
                start = perf_counter()
                packet = subprocess.check_output([*pilot.PY, str(root / (label + ".py")),
                                                  "--snapshot", revision, "context", "core-0.28"], cwd=pilot.ROOT)
                elapsed = round((perf_counter()-start)*1000, 2)
                text = packet.decode("utf-8")
                row = result["runs"].setdefault(label, {"card": text, "utf8_bytes": len(packet), "cli_ms": []})
                assert row["card"] == text
                row["cli_ms"].append(elapsed)
        if record:
            sys.path.insert(0, str(pilot.ROOT / "tools"))
            import m289_diagnostic
            m289_diagnostic.verify_package()
            import runtime289
            profile = root / "profile"
            profile.mkdir()
            with runtime289.LocalProvider(profile) as provider:
                for row in result["runs"].values():
                    prompt = question + "\n\nМатериалы:\n" + row["card"]
                    row["answer"], row["usage"] = provider.complete(pilot.SYSTEM, prompt)
            result.update(system=pilot.SYSTEM, model=runtime289.MODEL_SHA256, runtime=runtime289.RUNTIME_SHA256)
            pilot.save(artifact, result)
        else:
            assert saved["baseline"] == BASE and saved["question"] == question and saved["system"] == pilot.SYSTEM
            for label,row in result["runs"].items():
                assert row["card"] == saved["runs"][label]["card"]
                assert row["utf8_bytes"] == saved["runs"][label]["utf8_bytes"]
        for label,row in result["runs"].items():
            print(label, row["utf8_bytes"], sha256(row["card"].encode()).hexdigest())


if __name__ == "__main__":
    main()
