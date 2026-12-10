"""Build the read-only, relocatable runtime used by the Lab chat."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
CORE = "ce802a464bc41929b9256efd7c18ab61a9383c1c"
SNAPSHOT = "30516bb093f3775066a381fbace5c5a6544d65f7"
PYTHON_ZIP = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"


def git(root, *args, data=None):
    return subprocess.run(["git", "--no-replace-objects", "-C", root, *args], input=data,
                          stdout=subprocess.PIPE, check=True).stdout


def write_checked(data, path, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected bytes for {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def prepare(dest, python_zip, git_distribution):
    inputs = HERE / "cognitive"
    dest.mkdir()
    with python_zip.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != PYTHON_ZIP:
            raise ValueError("Expected CPython 3.12.10 x64 embeddable distribution")
        stream.seek(0)
        with ZipFile(stream) as z:
            z.extractall(dest / "py")

    for name, digest in json.loads((inputs / "git-files.json").read_bytes()).items():
        source = git_distribution / name
        if name.startswith("mingw64/bin/"):
            target = dest / "git" / source.name
        else:
            target = dest / "notices" / name.removeprefix("mingw64/share/licenses/")
        write_checked(source.read_bytes(), target, digest)
    for name, digest in json.loads((inputs / "core-files.json").read_bytes()).items():
        write_checked(git(PROJECT, "show", CORE + ":" + name), dest / "core" / name, digest)

    for name in ("worker.py", "profile.json"):
        shutil.copyfile(inputs / name, dest / name)
    profile = json.loads((dest / "profile.json").read_bytes())
    if profile["commit"] != SNAPSHOT:
        raise ValueError("Unexpected historical source snapshot")
    objects = [SNAPSHOT]
    for spec in (SNAPSHOT + "^{tree}", SNAPSHOT + ":modules"):
        objects.append(git(PROJECT, "rev-parse", spec).decode().strip())
    for path, oid in profile["manifest"].items():
        if git(PROJECT, "rev-parse", SNAPSHOT + ":" + path).decode().strip() != oid:
            raise ValueError(f"Unexpected blob for {path}")
        objects.append(oid)
    repo = dest / "source.git"
    (repo / "objects/pack").mkdir(parents=True)
    (repo / "refs/heads").mkdir(parents=True)
    (repo / "config").write_bytes(b"[core]\n\tbare = true\n\trepositoryformatversion = 0\n")
    (repo / "HEAD").write_bytes(b"ref: refs/heads/snapshot\n")
    (repo / "refs/heads/snapshot").write_bytes((SNAPSHOT + "\n").encode())
    pack = git(PROJECT, "pack-objects", "--stdout", data=("\n".join(objects) + "\n").encode())
    git(repo, "index-pack", "--stdin", data=pack)
    actual = git(repo, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").decode().splitlines()
    if sorted(actual) != sorted(objects):
        raise ValueError("Incorrect source object set")
