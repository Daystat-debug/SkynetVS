"""Repeatable collection in fresh D: directories. No hidden answers accepted."""
import argparse
from collections import Counter
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from corpus import BASE, ROOT, OUT, examples, inventory, material, require
from trial import METHODS, run, train, read

DESKTOP = "069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba"


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, data):
    if path.suffix == ".gz":
        path.write_bytes(gzip.compress(encode(data), mtime=0))
    else:
        path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)+"\n").encode())


def sources():
    files = [*HERE.glob("*.py"), HERE / "examples.tsv", OUT / "protocol.md",
             *(ROOT / "skynet_v2").glob("*.py"),
             *(ROOT / "tools/architecture_a1").glob("*.py"), *(ROOT / "tools/architecture_a2").glob("*.py"),
             ROOT / "docs/maintenance/architecture_v2_01/baseline.json",
             ROOT / "docs/maintenance/architecture_a1/run-1.json.gz"]
    return {p.relative_to(ROOT).as_posix(): sha(p.read_bytes() if p.suffix == ".gz"
            else p.read_bytes().replace(b"\r\n", b"\n")) for p in files}


def validate_input(items):
    require(type(items) is list and 0 < len(items) <= 10000, "batch size")
    for x in items:
        require(set(x) == {"text","mode","id","group","reply","variants","fault"}, "unexpected keys")
        require(all(type(x[k]) is str and len(x[k]) <= 256 for k in x if k != "variants"), "text")
        require(x["id"] and not x["id"].startswith(("train/", "author/")) and x["group"] and x["text"], "id")
        require(x["mode"] in ("command","dictation") and x["fault"] in ("","silent","wrong"), "context")
        require(type(x["variants"]) is list and len(x["variants"]) <= 5 and
                all(type(s) is str and 0 < len(s) <= 256 for s in x["variants"]), "alternatives")
    require(len({x["id"] for x in items}) == len(items), "ids")


def launch(path, archive, tasks):
    env = {k: os.environ[k] for k in ("SystemRoot","PATH","WINDIR","COMSPEC","PATHEXT",
            "NUMBER_OF_PROCESSORS","PROCESSOR_ARCHITECTURE") if k in os.environ}
    for names, child in (("TEMP TMP TMPDIR","tmp"), ("HOME LOCALAPPDATA APPDATA USERPROFILE","local"),
                         ("XDG_CACHE_HOME PIP_CACHE_DIR PYINSTALLER_CONFIG_DIR","cache")):
        (path / child).mkdir()
        env.update({k: str(path / child) for k in names.split()})
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
               SKYNETVS_DESKTOP_PROFILE=str(path / "empty-profile"), PYTHON_DOTENV_DISABLED="1")
    src = path / "src"
    src.mkdir()
    blob = subprocess.check_output(["git","archive","--format=zip",DESKTOP,"--","main.py",
        "desktop_preview.py","desktop/cognitive/worker.py","modules","data","train/train_nlu.py",
        "tools/eval_nlu.py","tools/eval_nlu_risk_guard.py","tools/eval_nlu_risk_report.py"])
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        z.extractall(src)
    for name in ("tools/architecture_a1/boundary.py","tools/architecture_a1/replay.py",
                 "tools/architecture_a3/baseline.py","docs/maintenance/architecture_v2_01/baseline.json"):
        (src / name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / name, src / name)

    def invoke(cmd, cwd, stdin=b""):
        p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", *cmd], cwd=cwd,
                           input=stdin, env=env, capture_output=True, timeout=600)
        require(not p.returncode and not p.stderr, p.stderr.decode()[-1500:])
        return json.loads(p.stdout)

    legacy = invoke(["tools/architecture_a3/baseline.py", str(archive)], src,
                    encode([{k: x[k] for k in ("id","text","mode")} for x in tasks]))
    return legacy


def regression(raw):
    a1 = json.loads(gzip.decompress((OUT.parent / "architecture_a1/run-1.json.gz").read_bytes()))
    prior = {x["id"]: x for x in a1["trace"]}
    data = json.loads((ROOT / "data/intents.json").read_bytes())["intents"]
    stats, log = {}, []
    examples = [(k["intent"], s.strip().lower()) for k in data for s in k["examples"]]
    require(set(raw["classes"]) == {k["intent"] for k in data}, "classes")

    def boundary(row):
        return [e for e in row["events"] if e["event"] in ("dispatch","result")]

    for i, (label, text) in enumerate(examples):
        row = raw["trace"][i]
        require(row["text"] == text and row["id"] == f"train/{i}", "inventory order")
        same = boundary(row) == boundary(prior[row["id"]])
        frame = read(text).frame
        s = stats.setdefault(label, Counter())
        s.update(n=1, unchanged=int(same), classifier=int(raw["raw"][i][0] == label),
                 supported=int(frame.act == "request" and frame.skill == label),
                 misroute=int(frame.act == "request" and frame.skill != label))
        log.append(dict(id=row["id"], intent=label, unchanged=same, shadow=frame.fields()))
    probes = []
    for x in a1["raw_nlu"]:
        f = read(x["text"]).frame
        probes.append(dict(text=x["text"], intent=x["expected"], shadow=f.fields(),
                           unexpected=f.act == "request" and not f.hole and f.skill != x["expected"]))
    return dict(classes=stats, rows=log, probes=probes)


def predict(items, raw, model):
    dev = [r for r in examples() if r["split"] == "dev"]
    require(len(raw["raw"]) == 799+len(items)+len(dev), "alignment")
    choices = {"rules":0, "classifier":0}
    for i, x in enumerate(dev):
        for name in choices:
            item = dict(x, fault="", reply="", variants=[])
            choices[name] += run(item, name, raw["raw"][799+i], model)["frame"] == x["frame"]
    rows, elapsed = [], []
    for i, item in enumerate(items):
        row = dict(id=item["id"])
        times = {}
        for name in METHODS:
            start = time.perf_counter_ns()
            row[name] = run(item, name, raw["raw"][799+len(dev)+i], model)
            times[name] = time.perf_counter_ns() - start
        rows.append(row)
        elapsed.append(times)
    return dict(desktop=raw, rows=rows, dev=choices, simple=max(choices,key=choices.get)), elapsed


def main(args):
    lab = Path("D:/SkynetVS-Lab").resolve(strict=True)
    target = args.output.resolve()
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and sys.version_info[:2] == (3,12)
            and Path.cwd().resolve() == ROOT, "3.12 -I -S -B from root")
    require(target.parent == lab and not target.exists() and shutil.disk_usage(lab).free >= 1024**3, "fresh D: stand")
    closed = args.inputs is not None
    if closed:
        require(args.inputs.resolve().is_relative_to(lab), "laboratory inputs")
        items = json.loads(args.inputs.read_bytes())
        pin = json.loads((OUT/"summary.json").read_bytes())
        require(pin["sources"] == sources(), "freeze")
    else:
        items, answers = material()
    validate_input(items)
    target.mkdir()
    out = target/"evidence"
    out.mkdir()
    save(out/"inputs.json.gz", items)
    if not closed:
        save(out/"answers.json.gz", answers)
        save(out/"inventory.json.gz", inventory())
        save(out/"labels.json.gz", examples())
    frozen = sources()
    traces = []
    for i in (1, 2):
        folder = target/f"trial-{i}"
        folder.mkdir()
        model, training = train()
        if i == 1:
            save(out/"model.json", model)
            save(out/"training.json.gz", training)
        loaded = json.loads((out/"model.json").read_bytes())
        require(loaded == model and encode(training) == gzip.decompress((out/"training.json.gz").read_bytes()), "refit")
        if closed:
            require(sha((out/"model.json").read_bytes()) == pin["files"]["model.json"], "model")
        dev = [x for x in examples() if x["split"] == "dev"]
        raw = launch(folder, args.archive.resolve(), dev + items)
        legacy_time = raw.pop("timing")
        batch, times = predict(items, raw, loaded)
        batch["regression"] = regression(raw)
        save(out/f"perf-{i}.json.gz", dict(desktop_ns=legacy_time, local_ns=times))
        save(out/f"run-{i}.json.gz", batch)
        traces.append(sha(encode(batch)))
        if not closed:
            env = dict(os.environ)
            for k in ("TEMP","TMP","TMPDIR","HOME","APPDATA","LOCALAPPDATA","USERPROFILE","XDG_CACHE_HOME"):
                env[k] = str(folder / ("tmp" if k in ("TEMP","TMP","TMPDIR") else "local"))
            env["SKYNETVS_DESKTOP_PROFILE"] = str(folder/"empty-profile")
            p = subprocess.check_output([sys.executable,"-I","-S","-B","-X","utf8",str(HERE/"handoff.py"),
                                         str(target / f"owners-{i}")], env=env, timeout=600)
            save(out/f"owners-{i}.json.gz", json.loads(p))
    require(traces[0] == traces[1] and frozen == sources(), "drift")
    if not closed:
        from evaluate import score
        report = score(items, answers, batch, False)
        save(out/"scores.json.gz", report)
        print(report["stats"], report["routes"])
    summary = dict(base=BASE, desktop=DESKTOP, sources=frozen, closed=closed, trace=traces[0],
                   seed=3051, python=sys.version.split()[0], sklearn=raw["sklearn"],
                   cpu=os.getenv("PROCESSOR_IDENTIFIER"), windows=list(sys.getwindowsversion()[:3]),
                   archive="8659daefff1c6e74e1969688bc50adc8920cbcccbb016a4e81dd3cb64e3d4d93",
                   files={p.name: sha(p.read_bytes()) for p in out.iterdir()})
    save(out/"summary.json", summary)
    print(traces)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--inputs", type=Path)
    main(parser.parse_args())
