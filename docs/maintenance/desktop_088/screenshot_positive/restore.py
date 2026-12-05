"""Restore the reviewed source tree for the final Desktop 0.8.8 build decision."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = "e31781eceffcc7e1224b9e7687f3c7c047d3f638"
EXPECTED = "b4bb9fdca23390362b52de0a6083f636db50e0d8"


def tree(checkout):
    return subprocess.check_output(["git", "write-tree"], cwd=checkout, text=True).strip()


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    subprocess.run([sys.executable, "-B", HERE.parent / "screenshot_consent/restore.py", dest],
                   cwd=HERE.parents[3], check=True)
    if tree(dest) != BASE:
        raise ValueError("Unexpected screenshot consent tree")
    subprocess.run(["git", "apply", "--index", "-"], cwd=dest,
                   input=(HERE / "candidate.patch").read_bytes(), check=True)
    if tree(dest) != EXPECTED:
        raise ValueError("Unexpected final tree")
    subprocess.run(["git", "commit", "-m", "Restore reviewed Desktop 0.8.8 positive requests"],
                   cwd=dest, check=True)
    print(EXPECTED)
