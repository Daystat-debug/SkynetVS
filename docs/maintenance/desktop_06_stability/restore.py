"""Recover the exact shipping source trees from the accepted 0.6 candidate."""
import argparse
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
parent = runpy.run_path(str(HERE.parent / "desktop_06" / "restore.py"))
STEPS = (("stability.patch", "52ef530a5e3097a32e79be9b0b28c84444697978"),
         ("lab.patch", "71b3c91860829f79f0a6ff2925aed549c052f30b"),
         ("fixture.patch", "bee657f6c16e7f5cb10275e04891b3ad5a7f544d"))

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    parser.add_argument("--lane", choices=("preview", "lab", "fixture"), default="preview")
    options = parser.parse_args()
    directory = options.destination.resolve()
    parent["restore"](directory, "preview")
    git = parent["git"]
    count = ("preview", "lab", "fixture").index(options.lane) + 1
    for patch, expected in STEPS[:count]:
        data = git("show", "HEAD:docs/maintenance/desktop_06_stability/" + patch)
        git("apply", "--index", "-", cwd=directory, data=data)
        actual = git("write-tree", cwd=directory).decode().strip()
        if actual != expected:
            raise ValueError(f"{patch} gave {actual}, expected {expected}")
        git("commit", "-m", "Restore Desktop stability " + patch, cwd=directory)
        print(actual)
