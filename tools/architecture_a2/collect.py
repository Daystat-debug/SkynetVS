"""Two fresh process runs. The only output is a new D: lab directory."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check import ROOT, BASE, require, check_rows, check_controls, compare_a1
from negative import mutations


def save(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode())


def main(stand):
    lab = Path("D:/SkynetVS-Lab").resolve(strict=True)
    require(sys.flags.isolated and sys.dont_write_bytecode and sys.version_info[:2] == (3, 12), "Python 3.12 -I -B")
    require(stand.parent == lab and not stand.exists() and shutil.disk_usage(lab).free >= 256*1024**2,
            "fresh D:/SkynetVS-Lab directory, at least 256 MiB free")
    stand.mkdir()
    out = stand / "evidence"
    out.mkdir()
    for part in ("tmp", "local", "cache"):
        (stand / part).mkdir()
    env = {k: os.environ[k] for k in ("SystemRoot", "PATH", "WINDIR", "COMSPEC", "PATHEXT",
                                     "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE") if k in os.environ}
    for group, part in [("TEMP TMP TMPDIR", "tmp"), ("HOME LOCALAPPDATA APPDATA USERPROFILE", "local"),
                        ("XDG_CACHE_HOME PIP_CACHE_DIR PYINSTALLER_CONFIG_DIR", "cache")]:
        env.update({k: str(stand / part) for k in group.split()})
    env.update(SKYNETVS_DESKTOP_PROFILE=str(stand / "profile"), PYTHON_DOTENV_DISABLED="1")
    runs, controls = [], []
    for i in (1, 2):
        folder = stand / f"cases-{i}"
        for tool, target, flags in (("run", folder, ["-S"]), ("controls", stand / f"controls-{i}", [])):
            result = subprocess.run([sys.executable, "-I", "-B", *flags, "-X", "utf8", HERE / (tool + ".py"),
                                     target], cwd=stand, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=300)
            if result.returncode or result.stderr:
                raise RuntimeError((tool, result.returncode, result.stderr.decode()[-1500:]))
            if tool == "controls":
                controls.append(json.loads(result.stdout))
                save(out / f"controls-{i}.json", controls[-1])
            else:
                print(result.stdout.decode().strip(), flush=True)
                compressed = (folder / "trace.json.gz").read_bytes()
                runs.append(gzip.decompress(compressed))
                (out / f"run-{i}.json.gz").write_bytes(compressed)
    require(runs[0] == runs[1] and controls[0] == controls[1], "repeats")
    require(not (stand / "profile").exists(), "unexpected profile")
    rows = json.loads(runs[0])
    stats = check_rows(rows)
    compare_a1(rows)
    check_controls(controls[0])
    save(out / "negative.json", mutations(rows, controls[0]))
    sources = [*HERE.glob("*.py"), *(ROOT/"skynet_v2").glob("*.py")]
    save(out / "summary.json", dict(
        base=BASE, stats=stats, trace=hashlib.sha256(runs[0]).hexdigest(),
        python=sys.version.split()[0], sqlite=sqlite3.sqlite_version,
        sources={p.relative_to(ROOT).as_posix(): hashlib.sha256(
            p.read_bytes().replace(b"\r\n", b"\n")).hexdigest() for p in sources},
        sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir()}))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("stand", type=Path)
    main(cli.parse_args().stand.resolve())
