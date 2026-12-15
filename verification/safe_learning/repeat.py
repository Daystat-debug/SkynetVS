"""I14 reproduction. No repository, network or platform-specific dependencies."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DOC = ROOT / "docs/desktop/safe-learning"
GROUPS = {"plans": "plans.json", "cycle": "cycle.json", "history": "history.json",
          "lang": "lang-summary.json", "held": "held.json", "scope": "scope.json"}


def require(ok, label):
    if not ok:
        raise ValueError(label)


def sha(raw):
    return sha256(raw).hexdigest()


def canonical(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


def pins(folder, name):
    table = json.loads((folder / (name+"-pins.json")).read_bytes())
    if isinstance(table, list):
        result = {row["name"]: row for row in table}
        require(len(table) == len(result), "duplicate pin")
        return result
    return table


def unpack(path):
    blob = path.read_bytes()
    raw = gzip.decompress(blob)
    return dict(name=path.name, bytes=len(blob), raw_bytes=len(raw),
                sha256=sha(blob), raw_sha256=sha(raw))


def stream(path, expected, strict):
    actual = unpack(path)
    require(actual.keys() == expected.keys(), path.name)
    require(all(actual[k] == expected[k] for k in ("name", "raw_bytes", "raw_sha256")), path.name)
    if actual != expected:
        require(not strict, path.name + " compressed bytes")
        print("Compressed bytes differ, decompressed stream matches:", path.name, flush=True)
        return 1
    return 0


def load_index(strict):
    sources = json.loads((DOC / "source.json").read_bytes())
    for name, pin in sources.items():
        path = ROOT / name
        raw = path.read_bytes()
        if sha(raw) != pin:
            require(not strict, name)
            if path.suffix == ".gz":
                continue  # Checked below via the signed-off uncompressed stream digest.
            require(sha(canonical(path)) == pin, name)
            print("Line endings differ:", name)
    checked = set()
    for group in GROUPS:
        for name, item in pins(DOC, group).items():
            path = DOC / name
            if group == "cycle" and name.endswith(".jsonl.gz") and not path.exists():
                continue
            stream(path, item, strict)
            checked.add(path.relative_to(ROOT).as_posix())
    require(all(not name.endswith(".gz") or name in checked for name in sources), "unlisted gzip")
    manifest = ROOT / "package.json"
    if manifest.exists():
        entries = json.loads(manifest.read_bytes())
        streams = json.loads((ROOT / "version/streams.json").read_bytes())
        require(set(streams) == {s for s in entries if s.endswith(".gz")}, "package streams")
        for name, item in streams.items():
            stream(ROOT / name, dict(item, name=Path(name).name), strict)
        print("ZIP streams including CL4.2", len(streams))
    if strict and manifest.exists():
        present = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*")
                   if p.is_file() and p != manifest}
        require(present == entries.keys(), "package inventory")
        for name, pin in entries.items():
            require(sha((ROOT / name).read_bytes()) == pin, name)
        print("ZIP payload files", len(entries))
    print("Source files", len(sources), "packed and unpacked streams present", len(checked), flush=True)


def compare(dest, strict):
    differences = count = 0
    for group, summary in GROUPS.items():
        folder = dest / group
        old, fresh = pins(DOC, group), pins(folder, group)
        require(old.keys() == fresh.keys(), group)
        for name, item in old.items():
            stream(folder / name, fresh[name], True)
            differences += stream(folder / name, item, strict)
            count += 1
        require(canonical(DOC / summary) == (folder / summary).read_bytes(), summary)
        if strict:
            index = group+"-pins.json"
            require((DOC / index).read_bytes() == (folder / index).read_bytes(), index)
    for result in ("entry-tests.json", "recount-cycle.json", "recount-plans.json"):
        require(canonical(DOC / result) == (dest / result).read_bytes(), result)
    print("Unpacked streams verified", count, "different gzip files", differences, flush=True)


def invoke(name, *args):
    print(name, flush=True)
    subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", HERE / name, *args], check=True)


def content(dest):
    dest.mkdir()
    invoke("language_trials.py", dest / "lang")
    invoke("predict_held.py", DOC, dest / "held")
    invoke("check_held.py", DOC, dest / "held")
    invoke("scope.py", dest / "scope")
    invoke("history.py", dest / "history")
    invoke("export.py", "test", dest / "controls")
    (dest / "entry-tests.json").write_bytes((dest / "controls/entry-tests.json").read_bytes())
    invoke("plans.py", dest / "plans")
    invoke("check_plans.py", dest / "plans")
    invoke("recount_plans.py", dest / "plans", dest / "recount-plans.json")
    invoke("cycle.py", dest / "cycle")
    invoke("recount_cycle.py", dest / "cycle", dest / "recount-cycle.json")
    compare(dest, False)


if __name__ == "__main__":
    require(__debug__ and sys.version_info >= (3, 12), "CPython 3.12+, no -O")
    args = sys.argv[1:]
    if args[:1] == ["bytes"] and len(args) in (1, 2):
        load_index(True)
        if len(args) == 2:
            compare(Path(args[1]), True)
    elif args[:1] == ["content"] and len(args) == 2:
        load_index(False)
        content(Path(args[1]).resolve())
    else:
        raise SystemExit("repeat.py bytes [EXISTING_RUN] | content NEW_DIRECTORY")
