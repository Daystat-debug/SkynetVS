"""Reconstruct the source-only review tree from the previous Desktop checkpoint."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = "57bf8acf7e713b405237be08cf870a23b14e1873"
EXPECTED = "e31781eceffcc7e1224b9e7687f3c7c047d3f638"


def tree(dest):
    return subprocess.check_output(["git", "write-tree"], cwd=dest, text=True).strip()


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    subprocess.run([sys.executable, "-B", HERE.parent / "screenshot_review/restore.py", dest],
                   cwd=HERE.parents[3], check=True)
    if tree(dest) != BASE:
        raise ValueError("Unexpected previous candidate")
    subprocess.run(["git", "apply", "--index", "-"], cwd=dest, check=True,
                   input=(HERE / "candidate.patch").read_bytes())
    if tree(dest) != EXPECTED:
        raise ValueError("Unexpected restored source tree")
    subprocess.run(["git", "commit", "-m", "Restore Desktop 0.8.8 screenshot authorization"],
                   cwd=dest, check=True)
    print(EXPECTED)
