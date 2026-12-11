"""Run in a new laboratory directory. Never execute the Desktop composition."""
from pathlib import Path
import argparse
import gzip
import hashlib
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

ALLOWED = {"modules", "modules.action_contract", "modules.action_authority", "modules.action_broker"}


class NoLegacy:
    def find_spec(self, fullname, path, target=None):
        if (fullname in {"main", "desktop_preview"} or
                (fullname.startswith("modules.") and fullname not in ALLOWED)):
            raise ImportError("v1 unavailable in timer host: " + fullname)


sys.meta_path.insert(0, NoLegacy())
from cases import examples, crashes, maintenance, duplicate, VERIFIED, DENY, UNKNOWN, STOPS
from bench import Rig, Turn


def emit(record):
    print(json.dumps(record, sort_keys=True, ensure_ascii=False), flush=True)


def worker(folder, name):
    (setup, trigger, point, _) = {n: (a, b, c, i) for n, a, b, c, i in crashes()}[name]
    rig = Rig(folder, create=True, emit=emit)
    for i, item in enumerate(setup):
        rig.execute(i, item)
    rig.execute(len(setup), trigger, point)
    raise RuntimeError("injection point not reached")


def interrupted(folder, name, trigger, point, index):
    child = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", __file__,
                            str(folder), "--worker", name], capture_output=True, timeout=30)
    if child.returncode != 73 or child.stderr:
        raise RuntimeError((name, child.returncode, child.stderr.decode()[-1000:]))
    raw = [json.loads(row) for row in child.stdout.splitlines()]
    halt = raw.pop()
    if halt["stop"] != point:
        raise RuntimeError("wrong checkpoint")
    if index < len(STOPS):
        turn = Turn(**raw.pop()["interrupted_turn"])
    else:
        turn = None
    # Open abandoned databases read/write to allow SQLite hot-journal rollback.
    from contextlib import closing
    import sqlite3
    for db in ("journal", "timer"):
        with closing(sqlite3.connect((folder / (db + ".db")).as_uri() + "?mode=rw", uri=True)) as conn:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    from virtual import inspect
    cut = inspect(folder)
    rig = Rig(folder, create=False)
    rig.last = turn
    controls = []
    if index < len(STOPS):
        expected = None if index < 2 or index >= 10 else VERIFIED if index >= 6 else UNKNOWN
        controls = [maintenance("reconcile", expected),
                    duplicate(VERIFIED if index >= 6 else UNKNOWN if index >= 2 else DENY)]
    elif index == 99:
        controls = [maintenance("reconcile", None if point == "recovered" else VERIFIED)]
    else:
        controls = [maintenance("reconcile", VERIFIED)]
    after = [rig.execute(i + 100, item) for i, item in enumerate(controls)]
    rig.log.close()
    return dict(name=name, rows=raw, halt=halt, exit=child.returncode, cut=cut,
                interrupted=vars(turn) if turn else None, trigger=trigger, after=after)


def run(target):
    from check import check_rows
    target.mkdir()
    rows = []
    for name, steps in examples():
        path = target / name
        path.mkdir()
        rig = Rig(path, create=True)
        try:
            rows.append(dict(name=name, rows=[rig.execute(i, item) for i, item in enumerate(steps)]))
        finally:
            rig.log.close()
    for name, _, trigger, point, index in crashes():
        path = target / name
        path.mkdir()
        rows.append(interrupted(path, name, trigger, point, index))
    if any(n.startswith("modules.") and n not in ALLOWED for n in sys.modules):
        raise RuntimeError("unexpected legacy import")
    stats = check_rows(rows)
    data = json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    (target / "trace.json.gz").write_bytes(gzip.compress(data, mtime=0))
    emit(dict(stats=stats, sha256=hashlib.sha256(data).hexdigest()))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("target", type=Path)
    cli.add_argument("--worker")
    args = cli.parse_args()
    target = args.target.resolve()
    lab = Path("D:/SkynetVS-Lab").resolve(strict=True)
    if not sys.flags.isolated or not sys.dont_write_bytecode or not target.is_relative_to(lab) or target == lab:
        raise ValueError("use -I -S -B and a new D:/SkynetVS-Lab directory")
    if args.worker:
        worker(target, args.worker)
    else:
        run(target)
