"""Reconstruct the Desktop 0.8.8 candidate with the screenshot decision fix."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = "f11ede821911048e770a471120dbb12064d28774"


def restore(dest):
    subprocess.run([sys.executable, "-B", HERE.parent/"restore.py", dest],
                   cwd=HERE.parents[3], check=True)
    if subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=dest, text=True).strip() != BASE:
        raise ValueError("Unexpected base tree")
    subprocess.run(["git", "apply", "--index", "-"], cwd=dest, input=(HERE/"candidate.patch").read_bytes(),
                   check=True)
    tree = subprocess.check_output(["git", "write-tree"], cwd=dest, text=True).strip()
    if tree != json.loads((HERE/"delivery.json").read_bytes())["source_tree"]:
        raise ValueError("Unexpected candidate tree")
    subprocess.run(["git", "commit", "-m", "Restore Desktop Lab 0.8.8 screenshot scope"], cwd=dest, check=True)
    print(tree)


if __name__ == "__main__":
    restore(Path(sys.argv[1]).resolve())
