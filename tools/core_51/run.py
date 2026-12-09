"""Read a frozen task from JSON and emit a replayable certificate to stdout."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from application import apply
from skynet_subject_snapshot import Snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    args = parser.parse_args()
    data = json.loads(args.task.read_bytes())
    if set(data) != {"commit", "manifest", "question", "events", "arithmetic"}:
        parser.error("task fields")
    manifest = data["manifest"]
    if (type(data["arithmetic"]) is not bool or not isinstance(manifest, dict) or not manifest
            or not re.fullmatch("[0-9a-f]{40}", data["commit"])):
        parser.error("invalid snapshot or arithmetic flag")
    for path, oid in manifest.items():
        if (not re.fullmatch(r"[a-zA-Z0-9_./-]+\.py", path) or path.startswith(("/", "-"))
                or ".." in PurePosixPath(path).parts or not re.fullmatch("[0-9a-f]{40}", oid)):
            parser.error("invalid module path or blob")

    class TaskSnapshot(Snapshot):
        commit = expected_commit = data["commit"]

    TaskSnapshot.manifest = manifest
    result = apply(TaskSnapshot(), data["events"], data["question"], data["arithmetic"])
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n").encode())


if __name__ == "__main__":
    main()
