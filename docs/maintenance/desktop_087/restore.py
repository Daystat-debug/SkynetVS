"""Reconstruct the Desktop 0.8.7 candidate from its accepted 0.8.6 base."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = "ea9d1aef6fcdb66d80ea9a78602b9ca10d8fe98b"


def restore(dest):
    subprocess.run([sys.executable, "-B", HERE.parent/"desktop_086/restore.py", dest],
                   cwd=HERE.parents[2], check=True)
    if subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=dest, text=True).strip() != BASE:
        raise ValueError("Unexpected base tree")
    subprocess.run(["git", "apply", "--index", "-"], cwd=dest, input=(HERE/"candidate.patch").read_bytes(),
                   check=True)
    tree = subprocess.check_output(["git", "write-tree"], cwd=dest, text=True).strip()
    if tree != json.loads((HERE/"delivery.json").read_bytes())["source_tree"]:
        raise ValueError("Unexpected candidate tree")
    subprocess.run(["git", "commit", "-m", "Restore Desktop Lab 0.8.7 recording candidate"], cwd=dest, check=True)
    print(tree)


if __name__ == "__main__":
    restore(Path(sys.argv[1]).resolve())
