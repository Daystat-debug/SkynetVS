"""Reconstruct the clean source tree of either Windows acceptance build."""
from pathlib import Path
import argparse
import runpy

previous = runpy.run_path(str(Path(__file__).resolve().parents[1]/"desktop_04/restore.py"))
git = previous["git"]


def restore(dest, fixture):
    previous["restore"](dest, False)
    steps = [("desktop.patch", "2a38e69d28285b8e6f1046bf8c6faa5fde04689b")]
    if fixture:
        steps.append(("fixture.patch", "7863262f4b63308c3a59c5d8004d4551922b456c"))
    for name, tree in steps:
        patch = git("show", "HEAD:docs/maintenance/desktop_05/" + name)
        git("apply", "--index", "-", cwd=dest, data=patch)
        if git("write-tree", cwd=dest).decode().strip() != tree:
            raise ValueError(f"Incorrect tree for {name}")
        git("commit", "-m", "Reconstruct Desktop install sources " + tree[:8], cwd=dest)
        print(tree)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    parser.add_argument("--fixture", action="store_true")
    args = parser.parse_args()
    restore(args.destination.resolve(), args.fixture)
