"""Rebuild the Lab 0.8.6 source tree from the accepted Desktop 0.8.5 recipe."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = "405be21adb418b9707b4a98c861a13e6357c329f"
TARGET = "ea9d1aef6fcdb66d80ea9a78602b9ca10d8fe98b"


def restore(dest):
    subprocess.run([sys.executable, "-B", HERE.parent/"desktop_085/restore.py", dest], cwd=HERE.parents[2], check=True)
    tree = subprocess.check_output(["git","rev-parse","HEAD^{tree}"], cwd=dest, text=True).strip()
    if tree != BASE:
        raise ValueError(f"Unexpected Desktop 0.8.5 tree {tree}")
    subprocess.run(["git","apply","--index","-"], input=(HERE/"candidate.patch").read_bytes(), cwd=dest, check=True)
    tree = subprocess.check_output(["git","write-tree"], cwd=dest, text=True).strip()
    if tree != TARGET:
        raise ValueError(f"Unexpected Desktop 0.8.6 tree {tree}")
    subprocess.run(["git","commit","-m","Restore Lab 0.8.6 transport candidate"], cwd=dest, check=True)
    print(tree)


if __name__ == "__main__":
    restore(Path(sys.argv[1]).resolve())

