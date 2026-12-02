"""Recover the exact shipping source trees from the accepted 0.6 candidate."""
import argparse
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
parent = runpy.run_path(str(HERE.parent / "desktop_06" / "restore.py"))
STEPS = (("stability.patch", "add5d7a17e62359f37432943c13b11ee84e76612"),
         ("lab.patch", "56e82d64e5fe62ce0a1dd57060d43ffe78a21c95"),
         ("fixture.patch", "d83f202b6eeeb56f7c010fa1378b303ad295dfe5"))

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
