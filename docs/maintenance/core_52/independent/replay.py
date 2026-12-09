"""Reproduce the two independent Core 0.52 runs in a new local stand."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import zipfile

PACKAGE = Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE.parents[1] / "core_51/independent"))
from replay import compare, digest, git, read_json, require, run_process, write_json

FROZEN = "71e480dea2a892f8ae6e9492acf926a1f5088c1f"
CORPUS = "6c35e0971a0ad8bc6817148c0a0b49d8cd9f4bed"
ARCHIVE_SHA = "1fa5fada9202aac737d1ebe28fb2ee17564061cb18a12d08914d0294cd3b5904"


def restore(stand, env):
    archive = PACKAGE / "Core52-independent-input.zip"
    require(digest(archive.read_bytes()) == ARCHIVE_SHA, "archive SHA-256")
    inputs = stand / "input"
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        hashes = {name: digest(z.read(name)) for name in names}
        inventory = "input-sha256.json"
        require(len(names) == len(set(names)) == 33 and
                {k: v for k, v in hashes.items() if k != inventory} ==
                json.loads(z.read(inventory)), "archive inventory")
        for name in names:
            target = (inputs / name).resolve()
            require(target.is_relative_to(inputs), name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(name))

    plan = read_json(inputs / "control-plan.json")
    require(plan["snapshot"] == CORPUS and plan["frozen_implementation"] == FROZEN
            and plan["repetitions"] == 2, "plan identity")
    repo = stand / "corpus.git"
    git("init", "--bare", "--quiet", "--object-format=sha1", repo, env=env)
    bundle = inputs / "snapshot.bundle"
    git("-C", repo, "bundle", "verify", bundle, env=env)
    heads = git("-C", repo, "bundle", "unbundle", bundle, env=env).decode().splitlines()
    require(heads == [CORPUS + " refs/heads/control"], "bundle heads")
    source = read_json(inputs / "source-manifest.json")
    manifest = source["manifest"]
    require(source["commit"] == CORPUS and len(manifest) == 13, "source manifest")
    tree = git("-C", repo, "ls-tree", "-r", "-z", CORPUS, env=env).split(b"\0")
    require(sorted(tree) == sorted([b""] + [f"100644 blob {oid}\t{path}".encode()
            for path, oid in manifest.items()]), "complete snapshot tree")
    for path, oid in manifest.items():
        require(git("-C", repo, "cat-file", "blob", oid, env=env) ==
                (inputs / "sources" / path).read_bytes(), path)
    tasks = plan["ordinary_tasks"] + plan["architecture_tasks"]
    require(len(set(tasks)) == len(tasks) == 14 and
            {p.stem for p in (inputs / "tasks").glob("*.json")} == set(tasks), "task inventory")
    for name in tasks:
        task = read_json(inputs / "tasks" / (name + ".json"))
        require(task["commit"] == CORPUS and task["manifest"] == manifest, name)
    return plan, hashes, repo


def measure(stand, env, plan):
    results = stand / "results"
    runs = []
    for number in range(1, plan["repetitions"] + 1):
        repeat = f"run-{number}"
        series = {}
        for name in plan["ordinary_tasks"] + plan["architecture_tasks"]:
            task = f"input/tasks/{name}.json"
            series[name] = run_process(stand, env, repeat, name,
                                       "implementation/tools/core_52/probe.py", [task], [task])
        for kind in ("architecture_probe", "integrity_probe"):
            spec = plan[kind]
            script = "input/" + spec["script"]
            for name in spec["tasks"]:
                task = f"input/tasks/{name}.json"
                if kind == "architecture_probe":
                    label = name + "-architecture"
                    series[label] = run_process(stand, env, repeat, label, script,
                                                ["implementation", task], [script, task])
                else:
                    original = f"results/{repeat}/{name}.stdout"
                    for mutation in spec["mutations"]:
                        label = f"{name}-{mutation}"
                        series[label] = run_process(stand, env, repeat, label, script,
                            ["implementation", task, original, mutation], [script, task, original])
        require(len(series) == 26, "process count per repeat")
        runs.append(series)
    write_json(results / "comparison.json", [
        compare(results, label, runs[0][label], runs[1][label]) for label in runs[0]])
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    stand = parser.parse_args().stand.resolve()
    require(Path("D:/SkynetVS-Lab").resolve() in stand.parents, "stand directory")
    stand.mkdir()
    tmp = stand / "tmp"
    tmp.mkdir()
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp),
               PIP_CACHE_DIR=str(tmp / "pip"))
    plan, hashes, corpus = restore(stand, env)
    checkout = stand / "implementation"
    project = git("-C", PACKAGE, "rev-parse", "--show-toplevel", env=env).decode().strip()
    git("clone", "--local", "--shared", "--no-checkout", "--quiet", project, checkout, env=env)
    git("-C", checkout, "config", "core.autocrlf", "false", env=env)
    git("-C", checkout, "checkout", "--detach", "--quiet", FROZEN, env=env)

    def check_inputs():
        require(git("-C", checkout, "rev-parse", "HEAD", env=env).decode().strip() == FROZEN
                and not git("-C", checkout, "status", "--porcelain", "--untracked-files=all",
                            env=env), "frozen checkout")
        for name, sha in hashes.items():
            require(digest((stand / "input" / name).read_bytes()) == sha, name)

    check_inputs()
    runs = measure(stand, dict(env, GIT_DIR=str(corpus)), plan)
    check_inputs()
    write_json(stand / "results/processes.json", dict(
        implementation=FROZEN, snapshot=CORPUS, cwd=str(stand), git_dir=str(corpus),
        archive_sha256=ARCHIVE_SHA, files_sha256=hashes, python=sys.version,
        git=git("--version", env=env).decode().strip(), os=platform.platform(),
        python_exe_sha256=digest(Path(sys.executable).read_bytes()),
        git_exe_sha256=digest(Path(shutil.which("git")).read_bytes()), runs=runs))


if __name__ == "__main__":
    main()
