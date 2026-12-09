"""Reproduce the two Core 0.51 measurements in a new local stand (Python 3.12)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import zipfile


FROZEN = "dd862464373806025f07c79edbba9466108ede71"
CORPUS = "9b13c698b57a5867f42e94687c184c6ccf88b945"
ARCHIVE_SHA = "f9a176fb1969296c8a22c38743816df38c7db0d999335e5d64ae23358ead00e3"
PACKAGE = Path(__file__).resolve().parent
TASKS = [f"T{i:02}" for i in range(1, 20)]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode())


def read_json(path):
    return json.loads(path.read_bytes())


def git(*args, env):
    return subprocess.check_output(["git", "--no-replace-objects", *args], env=env)


def restore(stand, env):
    archive = PACKAGE / "Core51-independent-input.zip"
    require(digest(archive.read_bytes()) == ARCHIVE_SHA, "archive SHA-256")
    inputs = stand / "input"
    with zipfile.ZipFile(archive) as z:
        hashes = json.loads(z.read("input-sha256.json"))
        members = z.namelist()
        require(len(members) == len(set(members)) and
                set(members) == set(hashes) | {"input-sha256.json"}, "archive inventory")
        for name in members:
            dest = (inputs / name).resolve()
            require(dest.is_relative_to(inputs), name)
            data = z.read(name)
            if name in hashes:
                require(digest(data) == hashes[name], name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
    plan = read_json(inputs / "control-plan.json")
    require(plan["snapshot"] == CORPUS and plan["frozen_implementation"] == FROZEN
            and plan["ordinary_tasks"] == TASKS and plan["repetitions"] == 2, "control plan")
    probe = plan["integrity_probe"]
    require(probe == dict(id="T20", operation="substitute_proof_and_public",
                          donor="T02", recipient="T19"), "integrity plan")
    repo = stand / "corpus.git"
    git("init", "--quiet", "--bare", "--object-format=sha1", repo, env=env)
    bundle = inputs / "snapshot.bundle"
    git("-C", repo, "bundle", "verify", bundle, env=env)
    heads = git("-C", repo, "bundle", "unbundle", bundle, env=env).decode().splitlines()
    require(heads == [CORPUS + " refs/heads/control"], "bundle heads")
    inventory = read_json(inputs / "source-manifest.json")
    manifest = inventory["manifest"]
    require(inventory["commit"] == CORPUS and
            set(inventory["source_sha256"]) == set(manifest), "source inventory")
    tree = git("-C", repo, "ls-tree", "-r", "-z", CORPUS, env=env)
    entries = [f"100644 blob {oid}\t{path}".encode() for path, oid in manifest.items()]
    require(sorted(tree.split(b"\0")[:-1]) == sorted(entries), "snapshot tree")
    sources = inputs / "sources"
    require({p.relative_to(sources).as_posix() for p in sources.rglob("*") if p.is_file()}
            == set(manifest), "source paths")
    for path, oid in manifest.items():
        blob = git("-C", repo, "cat-file", "blob", oid, env=env)
        require(blob == (sources / path).read_bytes() and
                digest(blob) == inventory["source_sha256"][path], path)
    require({p.stem for p in (inputs / "tasks").glob("*.json")} == set(TASKS), "task set")
    for task in TASKS:
        data = read_json(inputs / "tasks" / (task + ".json"))
        require(data["manifest"] == manifest and data["commit"] == CORPUS, task)
    return plan, hashes, repo


def run_process(stand, env, repeat, task, script, args, input_paths):
    argv = [sys.executable, "-I", "-S", "-B", "-X", "utf8", script, *args]
    directory = stand / "results" / repeat
    directory.mkdir(exist_ok=True, parents=True)
    stdout = directory / (task + ".stdout")
    stderr = directory / (task + ".stderr")
    inputs = {path: digest((stand / path).read_bytes()) for path in input_paths}
    with stdout.open("xb") as out, stderr.open("xb") as err:
        process = subprocess.run(argv, env=env, cwd=stand, stdin=subprocess.DEVNULL,
                                 stdout=out, stderr=err)
    return dict(task=task, repeat=repeat, argv=argv, inputs_sha256=inputs,
                exit_code=process.returncode, stdout_sha256=digest(stdout.read_bytes()),
                stderr_sha256=digest(stderr.read_bytes()))


def compare(results, task, first, second):
    raw = [(results / repeat / (task + ".stdout")).read_bytes()
           for repeat in ("run-1", "run-2")]
    try:
        same_json = json.loads(raw[0]) == json.loads(raw[1])
    except (ValueError, UnicodeError):
        same_json = None
    return dict(task=task, stdout_identical=raw[0] == raw[1], json_equal=same_json,
                stderr_identical=first["stderr_sha256"] == second["stderr_sha256"],
                exit_codes=[first["exit_code"], second["exit_code"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path, help="New directory inside D:/SkynetVS-Lab")
    stand = parser.parse_args().stand.resolve()
    stand.mkdir(exist_ok=False)
    tmp = stand / "tmp"
    tmp.mkdir()
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp),
               PIP_CACHE_DIR=str(tmp / "pip"))
    plan, hashes, corpus = restore(stand, env)
    checkout = stand / "implementation"
    project = git("-C", PACKAGE, "rev-parse", "--show-toplevel", env=env).decode().strip()
    git("clone", "--local", "--shared", "--no-checkout", "--quiet", project, checkout, env=env)
    git("-C", checkout, "config", "core.autocrlf", "false", env=env)
    git("-C", checkout, "checkout", "--quiet", "--detach", FROZEN, env=env)
    def check_frozen():
        require(git("-C", checkout, "rev-parse", "HEAD", env=env).decode().strip() == FROZEN
                and not git("-C", checkout, "status", "--porcelain", "--untracked-files=all",
                            env=env), "frozen checkout")
    check_frozen()
    child_env = dict(env, GIT_DIR=str(corpus))
    runs = []
    probe = plan["integrity_probe"]
    for number in range(1, plan["repetitions"] + 1):
        repeat = f"run-{number}"
        series = {}
        for task in plan["ordinary_tasks"]:
            path = f"input/tasks/{task}.json"
            series[task] = run_process(stand, child_env, repeat, task,
                                       "implementation/tools/core_51/run.py", [path], [path])
        paths = [f"input/tasks/{probe['recipient']}.json",
                 f"results/{repeat}/{probe['recipient']}.stdout",
                 f"results/{repeat}/{probe['donor']}.stdout"]
        series[probe["id"]] = run_process(stand, child_env, repeat, probe["id"],
                                          "input/integrity_probe.py", ["implementation", *paths],
                                          paths)
        runs.append(series)
    check_frozen()
    for name, sha in hashes.items():
        require(digest((stand / "input" / name).read_bytes()) == sha, name)
    results = stand / "results"
    write_json(results / "processes.json", dict(
        cwd=str(stand), implementation=FROZEN, snapshot=CORPUS, archive_sha256=ARCHIVE_SHA,
        git_dir=str(corpus), python=sys.version, git=git("--version", env=env).decode().strip(),
        os=platform.platform(), python_exe_sha256=digest(Path(sys.executable).read_bytes()),
        git_exe_sha256=digest(Path(shutil.which("git")).read_bytes()), runs=runs))
    write_json(results / "comparison.json", [compare(results, task, runs[0][task], runs[1][task])
                                             for task in runs[0]])


if __name__ == "__main__":
    main()
