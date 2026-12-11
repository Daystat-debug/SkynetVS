"""Paired historical/lifecycle controls, with only previously published inputs."""
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent


def main(root, objects):
    api = runpy.run_path(str(HERE.parent/"core_55/open_checks.py"))
    root.mkdir(exist_ok=False)
    first = None
    repeats = []
    for n in (1,2):
        run = api["Run"](root/f"run-{n}")
        api["lifecycle"](run)
        api["historical"](run,objects)
        raw = api["enc"](dict(processes=run.records,scores=run.scores))
        name = f"run-{n}.json.gz"
        archive = gzip.compress(raw,mtime=0)
        (root/name).write_bytes(archive)
        repeats.append(dict(archive=name,sha256=api["sha"](archive)))
        def signature(row):
            norm = lambda s:s.replace(str(run.root),"$REPEAT")
            return dict(profile=row["profile"],op=row["op"],exit=row["exit"],argv=list(map(norm,row["argv"])),
                cwd=norm(row["cwd"]),objects=norm(row["GIT_DIR"] or ""),streams=[row[k] for k in ("stdin","stdout","stderr")],
                worker=[row.get("worker",{}).get(k) for k in ("stdin","stdout","stderr")])
        result = [signature(r) for r in run.records],run.scores
        if n==1:
            first = result
        elif first!=result:
            raise ValueError("historical/lifecycle repeat mismatch")
    (root/"comparison.json").write_bytes(api["enc"](dict(pairs=len(first[0]),scores=first[1],repeats=repeats))+b"\n")


if __name__=="__main__":
    root = Path(sys.argv[1]).resolve()
    if Path("D:/SkynetVS-Lab").resolve() not in root.parents:
        raise ValueError("use a new lab directory")
    main(root,Path(sys.argv[2]).resolve())
