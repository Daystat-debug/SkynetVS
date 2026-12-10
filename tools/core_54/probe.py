"""Research CLI. Commit the language result before calling the frozen proof transfer."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("core53_probe", HERE.parent/"core_53/probe.py")
core53 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core53)


def worker(payload):
    env = {k:os.environ[k] for k in ("SystemRoot", "WINDIR", "TMP", "TEMP", "TMPDIR") if k in os.environ}
    raw = subprocess.check_output([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(HERE/"worker.py")],
                                  input=core53.encode(payload), env=env, cwd=HERE)
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def execute(task, mode, journal, reply=None):
    if mode == "A":
        return dict(core53.execute(task, reply=reply), mode="A")
    reading, digest = worker(dict(question=task["question"], events=task["events"],
                                  reply=reply, journal=[] if mode == "C0" else journal, mode=mode))
    result = dict(mode=mode, reading=reading, reading_sha256=digest, proof=dict(state="not_attempted"))
    if reading["state"] == "unique":
        only, = reading["candidates"]
        original = task["question"] if reading.get("route") == "frozen_language" else None
        result["proof"] = core53.transfer(task, only, original)
    return result


def read(path):
    return json.loads(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    review = commands.add_parser("proposal")
    review.add_argument("event", type=Path)
    run = commands.add_parser("run")
    run.add_argument("task", type=Path)
    run.add_argument("--mode", required=True, choices=["A", "B", "C", "C0"])
    run.add_argument("--journal", type=Path)
    run.add_argument("--reply")
    args = parser.parse_args()
    if args.action == "proposal":
        result, _ = worker(dict(mode="proposal", event=read(args.event)))
    else:
        journal = read(args.journal) if args.journal and args.mode in ("B", "C") else []
        result = execute(read(args.task), args.mode, journal, args.reply)
    sys.stdout.buffer.write(core53.encode(result)+b"\n")


if __name__ == "__main__":
    main()
