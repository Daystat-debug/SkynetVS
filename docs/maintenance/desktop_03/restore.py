"""Reconstruct the validated source tree from a checkpoint checkout and three Git blobs."""
from pathlib import Path
import subprocess
import sys


def run(*args, cwd=None, data=None):
    return subprocess.run(["git", *args], cwd=cwd, input=data, capture_output=True, check=True).stdout


def restore(dest):
    if dest.exists():
        raise ValueError("Choose a new worktree directory")
    base = "69f5b37cacfe530a65905c13071a3367d3a7bac8"
    run("worktree", "add", "--detach", str(dest), base)
    for name, tree in (
        ("desktop_01/desktop.patch", "25cc00144cfcf55baefe6207e755e2cd35328210"),
        ("desktop_02/fix.patch", "900946b322cefa1211633bdf1495ebec1f01ba36"),
        ("desktop_03/desktop.patch", "cb9b2539ebbbfbd6b7895556349a69b319d7901b"),
    ):
        patch = run("show", "HEAD:docs/maintenance/"+name)
        run("apply", "--index", "-", cwd=dest, data=patch)
        assert run("write-tree", cwd=dest).decode().strip() == tree
    run("commit","-m","Reconstruct validated Desktop Preview 0.3 source tree",cwd=dest)
    print(tree)


if __name__ == "__main__":
    restore(Path(sys.argv[1]).resolve())
