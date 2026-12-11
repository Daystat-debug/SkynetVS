"""Collect an A1 candidate under D:/SkynetVS-Lab. No writes to the checkout."""
import argparse
import gzip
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
from boundary import ROOT, require
from check import check, digest, matrix, profile, validate
from inventory import BASE, git, inventory


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def collect(archive, target):
    require(sys.flags.isolated and sys.dont_write_bytecode, "use -I -B")
    require(Path.cwd().resolve() == ROOT, "run from repository root")
    lab = Path("D:/SkynetVS-Lab").resolve(strict=True)
    require(target.parent == lab and not target.exists(), "choose fresh stand under D:/SkynetVS-Lab")
    require(shutil.disk_usage(lab).free >= 1024**3, "allow 1 GiB for export and traces")
    target.mkdir()
    out, src = target / "evidence", target / "src"
    for folder in (out, src, target/"tmp", target/"cache", target/"local"):
        folder.mkdir()
    index = inventory()
    meta = dict(base=BASE, matrix=matrix(index), profiles=[], worker_ms=[], exits={},
                python=sys.version.split()[0], cpu=os.getenv("PROCESSOR_IDENTIFIER", "unknown"),
                windows=list(sys.getwindowsversion()[:3]), threads=1)
    (out / "inventory.json.gz").write_bytes(gzip.compress(encode(index), mtime=0))
    # Export only the measured source and data. Local profiles and working tree changes cannot enter.
    snapshot = git("-c", "core.autocrlf=false", "-c", "core.eol=crlf", "archive", "--format=zip", BASE, "--",
                   "main.py", "desktop_preview.py", "desktop/cognitive/worker.py", "modules",
                   "data", "tools", "train/train_nlu.py", "docs/maintenance/architecture_v2_01/baseline.json")
    with zipfile.ZipFile(io.BytesIO(snapshot)) as package:
        package.extractall(src)
    lab_tools = src / "tools/architecture_a1"
    lab_tools.mkdir()
    for name in ("boundary.py", "replay.py"):
        shutil.copyfile(HERE / name, lab_tools / name)
    env = {k: os.environ[k] for k in ("SystemRoot", "PATH", "WINDIR", "COMSPEC", "PATHEXT",
                                     "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE") if k in os.environ}
    for group, part in [("TEMP TMP TMPDIR", "tmp"), ("HOME LOCALAPPDATA APPDATA USERPROFILE", "local"),
                        ("XDG_CACHE_HOME PIP_CACHE_DIR PYINSTALLER_CONFIG_DIR", "cache")]:
        env.update({k: str(target / part) for k in group.split()})
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
               SKYNETVS_DESKTOP_PROFILE=str(target / "empty-profile"))

    def invoke(key, args, expected):
        before = time.perf_counter_ns()
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", *args], cwd=src, env=env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
        elapsed = (time.perf_counter_ns() - before) // 1_000_000
        meta["exits"][key] = result.returncode
        if result.returncode != expected:
            raise RuntimeError((key, result.returncode, result.stderr.decode()[-1500:]))
        return result, elapsed

    worker = ["tools/architecture_a1/replay.py", str(archive)]
    for n in (1, 2):
        result, elapsed = invoke(f"run-{n}", worker, 0)
        require(not result.stderr, result.stderr.decode()[:500])
        batch = json.loads(result.stdout)
        data, times = batch["decisions"], batch["timings_ns"]
        meta["worker_ms"].append(elapsed)
        meta["observations"] = validate(data)
        meta["profiles"].append(profile(data, times))
        encoded = encode(data)
        meta["decisions_sha256"] = digest(encoded)
        (out / f"run-{n}.json.gz").write_bytes(gzip.compress(encoded, mtime=0))
        (out / f"perf-{n}.json").write_bytes(encode(times) + b"\n")
    def historical(key, args):
        result, _ = invoke(key, args, 1)
        log = (result.stderr + result.stdout).decode().replace(str(src), "<export>").replace("\r\n", "\n")
        if key == "risk":
            (out / "risk.txt").write_bytes(log.encode())
        else:
            (out / (key + ".txt.gz")).write_bytes(gzip.compress(log.encode(), mtime=0))

    historical("risk", worker + ["--risk"])
    for key in ("timer_action_runtime", "volume_action_runtime"):
        historical(key, [f"tools/eval_{key}.py"])
    # Distinguish Windows checkout bytes from historical source pins. Only the
    # scratch export changes and only after both decision streams are complete.
    for path in (src / "modules").rglob("*.py"):
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    for key in ("timer_action_runtime", "volume_action_runtime"):
        historical(key + "_lf", [f"tools/eval_{key}.py"])
    require(not (target / "empty-profile").exists(), "unexpected profile")
    meta["sha256"] = {p.name: digest(p.read_bytes()) for p in sorted(out.iterdir())}
    (out / "summary.json").write_bytes((json.dumps(meta, indent=2, sort_keys=True) + "\n").encode())
    check(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    collect(args.archive.resolve(strict=True), args.target.resolve())
