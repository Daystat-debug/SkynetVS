"""Reconstruct the Desktop 0.8.7 candidate with the recording deadline fix."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = "228d1af6e5bd4657f7ae2f6d8ea1965c39dea7cd"


def restore(dest):
    subprocess.run([sys.executable, "-B", HERE.parent/"desktop_087/restore.py", dest],
                   cwd=HERE.parents[2], check=True)
    if subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=dest, text=True).strip() != BASE:
        raise ValueError("Unexpected base tree")
    subprocess.run(["git", "apply", "--index", "-"], cwd=dest, input=(HERE/"candidate.patch").read_bytes(),
                   check=True)
    tree = subprocess.check_output(["git", "write-tree"], cwd=dest, text=True).strip()
    if tree != json.loads((HERE/"delivery.json").read_bytes())["source_tree"]:
        raise ValueError("Unexpected candidate tree")
    subprocess.run(["git", "commit", "-m", "Restore Desktop Lab 0.8.7 recording deadlines"], cwd=dest, check=True)
    print(tree)


if __name__ == "__main__":
    restore(Path(sys.argv[1]).resolve())
