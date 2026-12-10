"""Replay the two independent Core 0.53 series from the pinned public input."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import shutil
import sys
import zipfile

PACKAGE = Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE.parents[1] / "core_51/independent"))
from replay import compare, digest, git, read_json, require, run_process, write_json

FROZEN = "ce802a464bc41929b9256efd7c18ab61a9383c1c"
ARCHIVE_SHA = "5cbcb1bde9d3f8aa291213dd6cff43b71cb06a0b94c8b4ead5937ebf6b77f138"
TASKS = [f"Q{i:02}" for i in range(1, 33)]


def restore(stand, env):
    archive = stand / "Core53-independent-input.zip"
    require(digest(archive.read_bytes()) == ARCHIVE_SHA, "archive SHA-256")
    inputs = stand / "input"
    inputs.mkdir()
    with zipfile.ZipFile(archive) as source:
        names = source.namelist()
        require(len(names) == len(set(names)) == 73, "archive members")
        for name in names:
            path = (inputs / name).resolve()
            require(path.is_relative_to(inputs), name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source.read(name))
    hashes = read_json(inputs / "input-sha256.json")
    require(len(hashes) == 72 and set(names) == set(hashes) | {"input-sha256.json"}, "inventory")
    for name, sha in hashes.items():
        require(digest((inputs / name).read_bytes()) == sha, name)
    hashes["input-sha256.json"] = digest((inputs / "input-sha256.json").read_bytes())

    plan = read_json(inputs / "control-plan.json")
    snaps = read_json(inputs / "source-manifests.json")["snapshots"]
    require(len(snaps) == 3 and set(plan["snapshots"]) == set(snaps), "snapshots")
    repo = stand / "corpus.git"
    git("init", "--quiet", "--bare", "--object-format=sha1", repo, env=env)
    bundle = inputs / "snapshot.bundle"
    git("-C", repo, "bundle", "verify", bundle, env=env)
    heads = git("-C", repo, "bundle", "unbundle", bundle, env=env).decode().splitlines()
    require({h.split()[0] for h in heads} == set(snaps), "bundle heads")
    for head in heads:
        oid, ref = head.split()
        if ref.startswith("refs/heads/"):
            git("-C", repo, "update-ref", ref, oid, env=env)
    sources = {}
    for rev, manifest in snaps.items():
        tree = git("-C", repo, "ls-tree", "-r", "-z", rev, env=env)
        expected = [f"100644 blob {oid}\t{path}".encode() for path, oid in manifest.items()]
        require(sorted(tree.split(b"\0")) == sorted([b"", *expected]), "tree " + rev)
        for path, oid in manifest.items():
            blob = git("-C", repo, "cat-file", "blob", oid, env=env)
            name = f"sources/{rev}/{path}"
            require(blob == (inputs / name).read_bytes(), name)
            sources[name] = dict(blob=oid, sha256=digest(blob))
    require(len(sources) == 35, "source count")
    for task in TASKS:
        data = read_json(inputs / "tasks" / (task + ".json"))
        require(data["manifest"] == snaps[data["commit"]], task)
    return plan, hashes, sources, repo


def verify_plan(plan, inputs):
    require(plan["frozen_implementation"] == FROZEN and
            (plan["trial_count"], plan["repetitions"], plan["process_count"]) == (66, 2, 132),
            "frozen plan")
    expected = {}
    for task in TASKS:
        path = f"tasks/{task}.json"
        expected[task + "-baseline"] = [path, "--mode", "baseline"]
        expected[task + "-independent"] = [path, "--mode", "independent", "--inspect-alternatives"]
    for task in ("Q11", "Q24"):
        reply = (inputs / "replies" / (task + ".txt")).read_bytes().decode()
        expected[task + "-reply"] = [f"tasks/{task}.json", "--mode", "independent",
                                     "--reply", reply, "--inspect-alternatives"]
    trials = plan["trials"]
    require(len(trials) == 66 and {t["id"]: t["args"] for t in trials} == expected and
            all(t["task"] == t["id"].split("-")[0] for t in trials), "trial arguments")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path, help="Prepared stand with archive and frozen checkout")
    stand = parser.parse_args().stand.resolve()
    require(Path("D:/SkynetVS-Lab").resolve() in stand.parents, "stand location")
    checkout = stand / "implementation"
    inputs = stand / "input"
    tmp = stand / "tmp"
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), PIP_CACHE_DIR=str(tmp / "pip"))
    env.pop("GIT_DIR", None)
    plan, hashes, sources, corpus = restore(stand, env)
    verify_plan(plan, inputs)

    def verify_inputs():
        require(git("-C", checkout, "rev-parse", "HEAD", env=env).decode().strip() == FROZEN and
                not git("-C", checkout, "status", "--porcelain", "--untracked-files=all", env=env),
                "frozen checkout")
        for name, sha in hashes.items():
            require(digest((inputs / name).read_bytes()) == sha, name)

    verify_inputs()
    results = stand / "results"
    results.mkdir()
    child_env = dict(env, GIT_DIR=str(corpus))
    script = str(checkout / "tools/core_53/probe.py")
    runs = []
    metadata = dict(implementation=FROZEN, archive_sha256=ARCHIVE_SHA, cwd=str(stand),
                    git_dir=str(corpus), snapshots=plan["snapshots"], source_blobs=sources,
                    files_sha256=hashes, python=sys.version, os=platform.platform(),
                    python_exe_sha256=digest(Path(sys.executable).read_bytes()),
                    git=git("--version", env=env).decode().strip(),
                    git_exe_sha256=digest(Path(shutil.which("git")).read_bytes()), runs=runs)
    for number in range(1, plan["repetitions"] + 1):
        repeat = f"run-{number}"
        series = {}
        runs.append(series)
        for trial in plan["trials"]:
            label = trial["id"]
            path, *flags = trial["args"]
            files = ["input/" + path]
            if "--reply" in flags:
                files.append("input/replies/" + trial["task"] + ".txt")
            start = datetime.now(timezone.utc).isoformat()
            record = run_process(stand, child_env, repeat, label, script,
                                 [str(inputs / path), *flags], files)
            series[label] = dict(record, start_utc=start, end_utc=datetime.now(timezone.utc).isoformat())
            write_json(results / "processes.json", metadata)
        print(repeat, len(series), flush=True)
    write_json(results / "comparison.json", [
        compare(results, label, runs[0][label], runs[1][label]) for label in runs[0]])
    verify_inputs()


if __name__ == "__main__":
    main()
