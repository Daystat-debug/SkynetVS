"""Create a clean Desktop source worktree; --fixture selects the 0.4.1 test release."""
import argparse
from pathlib import Path
import runpy

previous = runpy.run_path(str(Path(__file__).resolve().parents[1]/"desktop_03/restore.py"))
git = previous["run"]


def restore(dest, fixture):
    previous["restore"](dest)
    patches=[("desktop.patch","5c573c81fbe7534f2e5e8764dfb13b7aa27d754a")]
    if fixture:
        patches.append(("fixture.patch","2476f2fd65080586342ea213a23a0c2dc0845718"))
    for name,expected in patches:
        git("apply","--index","-",cwd=dest,data=git("show","HEAD:docs/maintenance/desktop_04/"+name))
        actual=git("write-tree",cwd=dest).decode().strip()
        if actual!=expected:
            raise ValueError(f"{name}: reconstructed {actual}, expected {expected}")
        git("commit","-m","Reconstruct Desktop update sources "+expected[:8],cwd=dest)
    print(expected)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("destination",type=Path)
    parser.add_argument("--fixture",action="store_true")
    args=parser.parse_args()
    restore(args.destination.resolve(),args.fixture)
