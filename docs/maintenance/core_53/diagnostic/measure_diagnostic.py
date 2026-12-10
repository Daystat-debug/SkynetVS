"""Run the frozen diagnostic CLI on the published corpus in a prepared stand."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sys
import zipfile

INDEPENDENT = Path(__file__).resolve().parents[1] / "independent"
sys.path.insert(0, str(INDEPENDENT))
from measure import ARCHIVE_SHA, FROZEN, TASKS, restore
from replay import compare, digest, git, read_json, require, run_process, write_json

PRIMARY = "1eae9d32b3d304563fe3d605d3cbe28a22d8c8b1"
DIAGNOSTIC_SHA = "4473c6414f1d88b7ac990a2034661610507b013296dd0e935cefad0ba40fa8ec"
STAGE = "docs/maintenance/core_53/"


def verify_checkpoint(checkout, env):
    def blob(revision, name):
        return git("-C", checkout, "cat-file", "blob", revision + ":" + name, env=env)

    counts = {}
    for rev, prefix, manifest in [
        (FROZEN, "", STAGE + "sha256.json"),
        (PRIMARY, STAGE + "independent/", "sha256.json"),
    ]:
        inventory = json.loads(blob(rev, prefix + manifest))
        for path, sha in inventory.items():
            require(digest(blob(rev, prefix + path)) == sha, path)
        counts[rev] = len(inventory)
    require(counts == {FROZEN: 17, PRIMARY: 273}, "checkpoint inventories")
    require(not git("-C", checkout, "diff", "--name-only", FROZEN, PRIMARY, "--",
                    "tools", "modules", env=env), "implementation changes")
    return counts


def read_diagnostic(stand):
    archive = stand / "Core53-diagnostic-input.zip"
    require(digest(archive.read_bytes()) == DIAGNOSTIC_SHA, "diagnostic archive")
    root = stand / "diagnostic"
    root.mkdir()
    with zipfile.ZipFile(archive) as source:
        inventory = json.loads(source.read("input-sha256.json"))
        names = source.namelist()
        require(len(names) == 30 and len(inventory) == 29 and
                set(names) == set(inventory) | {"input-sha256.json"}, "diagnostic members")
        for name in names:
            data = source.read(name)
            path = (root / name).resolve()
            require(path.is_relative_to(root), name)
            if name in inventory:
                require(digest(data) == inventory[name], name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    inventory["input-sha256.json"] = digest((root / "input-sha256.json").read_bytes())
    plan = read_json(root / "diagnostic-plan.json")
    require(plan["frozen_implementation"] == FROZEN and
            (plan["trial_count"], plan["repetitions"], plan["process_count"]) == (28, 2, 56),
            "diagnostic plan")
    trials = plan["trials"]
    tasks = {trial["task"] for trial in trials}
    require(len(trials) == len(tasks) == 28 and tasks <= set(TASKS) and {"Q11", "Q24"} <= tasks,
            "diagnostic tasks")
    for trial in trials:
        task = trial["task"]
        path, ref = f"tasks/{task}.json", f"references/{task}.json"
        require(trial["id"] == task + "-diagnostic" and trial["task_path"] == path and
                trial["reference_path"] == ref and ref in inventory and
                trial["diagnostic_args"] == [path, "--mode", "diagnostic", "--reference", ref],
                task)
    return plan, inventory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    stand = parser.parse_args().stand.resolve()
    require(Path("D:/SkynetVS-Lab").resolve() in stand.parents, "stand location")
    tmp = stand / "tmp"
    checkout = stand / "implementation"
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), PIP_CACHE_DIR=str(tmp / "pip"))
    env.pop("GIT_DIR", None)
    counts = verify_checkpoint(checkout, env)
    original, public_hashes, sources, corpus = restore(stand, env)
    plan, ref_hashes = read_diagnostic(stand)
    inputs = {"input/" + name: sha for name, sha in public_hashes.items()}
    inputs.update({"diagnostic/" + name: sha for name, sha in ref_hashes.items()})

    def check_inputs():
        require(git("-C", checkout, "rev-parse", "HEAD", env=env).decode().strip() == FROZEN and
                not git("-C", checkout, "status", "--porcelain", "--untracked-files=all", env=env),
                "frozen checkout")
        for path, sha in inputs.items():
            require(digest((stand / path).read_bytes()) == sha, path)

    check_inputs()
    results = stand / "results"
    results.mkdir()
    runs = []
    meta = dict(implementation=FROZEN, independent_checkpoint=PRIMARY, checked_inventory_counts=counts,
                independent_zip_sha256=ARCHIVE_SHA, diagnostic_zip_sha256=DIAGNOSTIC_SHA,
                cwd=str(stand), git_dir=str(corpus), snapshots=original["snapshots"],
                source_blobs=sources, inputs_sha256=inputs, python=sys.version, os=platform.platform(),
                git=git("--version", env=env).decode().strip(), runs=runs)
    child_env = dict(env, GIT_DIR=str(corpus))
    script = str(checkout / "tools/core_53/probe.py")
    for number in range(1, plan["repetitions"] + 1):
        repeat = f"run-{number}"
        series = {}
        runs.append(series)
        for trial in plan["trials"]:
            task, *flags, ref = trial["diagnostic_args"]
            paths = ["input/" + task, "diagnostic/" + ref]
            args = [str(stand / paths[0]), *flags, str(stand / paths[1])]
            label = trial["id"]
            start = datetime.now(timezone.utc).isoformat()
            record = run_process(stand, child_env, repeat, label, script, args, paths)
            series[label] = dict(record, start_utc=start, end_utc=datetime.now(timezone.utc).isoformat())
            write_json(results / "processes.json", meta)
        print(repeat, len(series), flush=True)
    write_json(results / "comparison.json", [
        compare(results, label, runs[0][label], runs[1][label]) for label in runs[0]])
    check_inputs()


if __name__ == "__main__":
    main()
