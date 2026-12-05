"""Restore the listening candidate in a fresh detached worktree from a checkpoint checkout."""
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EXPECTED = "25698bd4fbd6c36e6dceb3c55a51a84b294701f4"


def restore(dest):
    subprocess.run([sys.executable, "-B", str(HERE.parent/"desktop_06_stability/restore.py"),
                    str(dest), "--lane", "lab"], check=True)
    git = runpy.run_path(str(HERE.parent/"desktop_06/restore.py"))["git"]
    data = git("show", "HEAD:docs/maintenance/desktop_08a/candidate.patch")
    git("apply", "--index", "-", cwd=dest, data=data)
    tree = git("write-tree", cwd=dest).decode().strip()
    if tree != EXPECTED:
        raise ValueError(f"Unexpected candidate {tree}")
    git("commit", "-m", "Restore Desktop 0.8A listening candidate", cwd=dest)
    print(tree)


if __name__ == "__main__":
    restore(Path(sys.argv[1]).resolve())
