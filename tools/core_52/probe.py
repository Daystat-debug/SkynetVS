"""Frozen local JSON task -> replayable certificate. No source execution."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chains
from skynet_subject_snapshot import Snapshot

NO_RECORD = object()

def snapshot(task):
    if (not re.fullmatch("[0-9a-f]{40}", task["commit"]) or not task["manifest"]
            or not isinstance(task["manifest"], dict)):
        raise ValueError("invalid snapshot")
    for path, oid in task["manifest"].items():
        if (not re.fullmatch(r"[a-zA-Z0-9_./-]+\.py", path) or path.startswith(("/", "-"))
                or ".." in PurePosixPath(path).parts or not re.fullmatch("[0-9a-f]{40}", oid)):
            raise ValueError("invalid module")
    class TaskSnapshot(Snapshot):
        commit = expected_commit = task["commit"]
        manifest = task["manifest"]
    return TaskSnapshot()


def execute(task, record=NO_RECORD):
    flag = "knowledge" if "knowledge" in task else "arithmetic"
    if set(task) - {"type_policy"} != {"commit","manifest","events","question",flag} or type(task[flag]) is not bool:
        raise ValueError("task fields")
    policy = task.get("type_policy", "conditional")
    if policy not in ("conditional","proved"):
        raise ValueError("type policy")
    src = snapshot(task)
    if record is NO_RECORD:
        return chains.apply(src, task["events"], task["question"], task[flag], policy)
    try:
        view = chains.admit(src, task["events"], task["question"], task[flag], record, policy)
    except chains.Undetermined as exc:
        return dict(state="rejected", reason=str(exc))
    return dict(state="answered", public=view)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("--verify-record", type=Path)
    args = parser.parse_args()
    result = execute(json.loads(args.task.read_bytes()),
                     json.loads(args.verify_record.read_bytes()) if args.verify_record else NO_RECORD)
    sys.stdout.buffer.write((json.dumps(result, sort_keys=True, ensure_ascii=False) + "\n").encode())
