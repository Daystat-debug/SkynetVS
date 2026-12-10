"""Materialize only hash-pinned code, knowledge and historical Git objects."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
CORE = "ce802a464bc41929b9256efd7c18ab61a9383c1c"
DESKTOP = "30516bb093f3775066a381fbace5c5a6544d65f7"


def git(root, *args, data=None):
    return subprocess.run(["git", "--no-replace-objects", "-C", root, *args],
                          input=data, stdout=subprocess.PIPE, check=True).stdout


def prepare(stand):
    if Path("D:/SkynetVS-Lab").resolve() not in stand.parents:
        raise ValueError("Expected a dedicated D: stand")
    runtime = stand / "runtime"
    runtime.mkdir(exist_ok=True)
    for path, digest in json.loads((HERE / "core-files.json").read_bytes()).items():
        data = git(PROJECT, "show", CORE + ":" + path)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(path)
        target = runtime / "core" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    profile = json.loads((HERE / "profile.json").read_bytes())
    if profile["commit"] != DESKTOP:
        raise ValueError("Unexpected source snapshot")
    repo = runtime / "source.git"
    repo.mkdir()
    git(repo, "init", "--quiet", "--bare", "--object-format=sha1")
    objects = {"commit": [DESKTOP], "tree": [], "blob": list(profile["manifest"].values())}
    for spec in (DESKTOP + "^{tree}", DESKTOP + ":modules"):
        objects["tree"].append(git(PROJECT, "rev-parse", spec).decode().strip())
    ids = [oid for group in objects.values() for oid in group]
    pack = git(PROJECT, "pack-objects", "--stdout", data=("\n".join(ids) + "\n").encode())
    git(repo, "index-pack", "--stdin", data=pack)
    for path, oid in profile["manifest"].items():
        if git(repo, "rev-parse", DESKTOP + ":" + path).decode().strip() != oid:
            raise ValueError(path)
    for name in ("profile.json", "worker.py"):
        shutil.copyfile(HERE / name, runtime / name)
    (runtime / "python.txt").write_text(str(Path(sys._base_executable).resolve()), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    prepare(parser.parse_args().stand.resolve())
