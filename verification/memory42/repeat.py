"""Replay the open freeze, including the two first-lesson runs. No external grading."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

CODE = Path(__file__).resolve().parent
ROOT = CODE.parents[1]
DOC = ROOT / "docs/desktop/memory42"
PYTHON = [sys.executable, "-I", "-S", "-B", "-X", "utf8"]
RUNTIME = "c44abbdc852e8439c3983f1d572f4d8f44a8c3d9366da46b52bbb471d45e24ab"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def same(name, value):
    actual = value.read_bytes() if isinstance(value, Path) else value
    expected = (DOC / name).read_bytes()
    assert actual == expected, (name, sha256(actual).hexdigest(), sha256(expected).hexdigest())
    print("matched", name, flush=True)


def run(script, *args):
    return subprocess.check_output([*PYTHON, CODE / script, *args], cwd=ROOT)


def history(dest):
    dest.mkdir()
    for mode in ("cl4", "cl41"):
        run(CODE.parent / "cl41_trials.py", dest / "open", mode)
    run(CODE.parent / "cl41_controls.py", dest / "checks")
    run("replay41.py", dest)
    same("before42.json", dest / "before42.json")


def candidate(dest):
    dest.mkdir()
    manifest = DOC / "runtime42.json"
    assert digest(manifest) == RUNTIME
    files = json.loads(manifest.read_bytes())
    assert len(files) == 20
    copy = dest / "isolated"
    for path, pin in files.items():
        out = copy / path
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, out)
        assert digest(out) == pin, path
    teacher = DOC / "control/teacher.json"
    questions = DOC / "control/questions.json"
    run(copy / "verification/memory42/entry42.py", RUNTIME, dest / "open",
        teacher, digest(teacher), questions, digest(questions))
    pair = [digest(dest / "open" / f"{name}.json") for name in ("sessions", "predictions")]
    assert pair == json.loads((DOC / "dev.json").read_bytes())["streams"]["matrix"]["runs"][0]
    print("isolated", *pair, flush=True)
    print(run("recount42.py", DOC).decode().strip(), flush=True)
    for mode in ("dev", "rail"):
        run("test42.py", dest / mode, mode)
        same(mode + ".json", dest / mode / "summary.json")
    run("recount42.py", "pack", dest / "dev", dest / "rail", dest / "stream42.json.gz")
    same("stream42.json.gz", dest / "stream42.json.gz")
    run("diagnostics42.py", dest / "diagnostics.json")
    same("diagnostics.json", dest / "diagnostics.json")


def bridge(dest):
    inputs = dest / "corpus/run"
    inputs.parent.mkdir(parents=True)
    forecast = dest / "forecast"
    forecast.mkdir()
    run("journals42.py", inputs)
    for view in ("journal", "russian"):
        name = view + ".json"
        run("reader42.py", view, inputs / name, forecast / name)
    same("accepted.md", run("check_signal.py", dest))
    run("score42.py", inputs, forecast, dest / "results")
    same("bridge.json", dest / "results/bridge.json")
    run("amend42.py", inputs, dest / "amend42.json")
    same("amend42.json", dest / "amend42.json")
    for view in ("journal", "russian"):
        assert digest(dest / "results" / (view + ".json")) == (
            "3ea288a6d6d874b1c85d91ec9e148f2666b0a079885dc74a5b40f3690538fe4e")


def first(dest):
    dest.mkdir()
    for name in ("bound16", "truth16"):
        same(name + ".json", run(name + ".py"))
    for name in ("a", "b"):
        run("run16.py", dest / name)
        for file in ("summary16.json", "chunks16.json"):
            same(file, dest / name / file)
    same("matrix16.md", run("matrix16.py", dest / "a", dest / "b"))
    same("recount16.json", run("recount16.py", dest / "a").replace(b"\r\n", b"\n"))


def loop(dest):
    run("loop16.py", dest)
    run("loopplans16.py", dest / "atlas.json")
    run("loopcheck16.py", dest, dest.parent / "loop16.json")
    same("loop16.json", dest.parent / "loop16.json")


def swarm():
    for suite in ("board", "revision", "mail", "view"):
        run(ROOT / f".agents/skills/skynetvs-swarm/scripts/test_{suite}.py")


def verify_package():
    index = ROOT / "SHA256.txt"
    lines = index.read_text("utf8").splitlines()
    expected = {p: h for h, p in (line.split("  ", 1) for line in lines)}
    actual = {f.relative_to(ROOT).as_posix(): digest(f)
              for f in ROOT.rglob("*") if f.is_file() and f != index}
    assert len(lines) == len(expected) and actual == expected, "package inventory"
    print("package", len(actual), "matched", flush=True)


def main():
    if not __debug__ or len(sys.argv) not in (2, 3):
        raise SystemExit("repeat.py NEW_DIRECTORY [open|all|package] (without -O)")
    mode = sys.argv[2] if len(sys.argv) == 3 else "all"
    if mode not in ("open", "all", "package"):
        raise SystemExit(mode)
    dest = Path(sys.argv[1]).resolve()
    if dest.is_relative_to(ROOT):
        raise SystemExit("select a new directory outside the source tree")
    if mode == "package":
        verify_package()
    dest.mkdir()
    (dest / "tmp").mkdir()
    os.environ.update({k: str(dest / "tmp") for k in ("TMP", "TEMP", "TMPDIR")})
    if mode == "open":
        candidate(dest / "cl42")
        bridge(dest / "dialogue")
    else:
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(f, dest / f.__name__) for f in (first, loop, candidate, history, bridge)]
            jobs.append(pool.submit(swarm))
            for job in jobs:
                job.result()
        same("inspect16.json", run("inspect16.py", dest / "first/a", dest / "loop"))
    print("PASS", mode, flush=True)


if __name__ == "__main__":
    main()
