"""Stage only the public Lab fixture accepted with Desktop 0.6.2. No signing key required."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import time

CHECKPOINT = "1e5039939e6557c5d3d55a5346c4055e1fa2099e"
MANIFEST = "docs/maintenance/desktop_06_stability/feeds/lab.json"
ROOT = Path(__file__).resolve().parents[2]


def verify_catalog(root, envelope, release):
    expected = {"lab", "lab/package.zip", "lab/release.json"}
    if root.is_symlink() or root.is_junction():
        raise ValueError("Unexpected catalog redirection")
    paths = list(root.rglob("*"))
    if {p.relative_to(root).as_posix() for p in paths} != expected:
        raise ValueError("Catalog already occupied or incomplete")
    if any(p.is_symlink() or getattr(p.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
           for p in paths):
        raise ValueError("Unexpected catalog redirection")
    if (root / "lab/release.json").read_bytes() != envelope:
        raise ValueError("Different owner decision")
    package = root / "lab/package.zip"
    with package.open("rb") as f:
        if package.stat().st_size != release["size"] or hashlib.file_digest(f, "sha256").hexdigest() != release["sha256"]:
            raise ValueError("Package differs from accepted digest")


def prepare(package, root):
    # This Git object contains the already signed owner decision. Never construct or renew one.
    raw = subprocess.check_output(["git", "-C", str(ROOT), "show", f"{CHECKPOINT}:{MANIFEST}"])
    release = json.loads(base64.b64decode(json.loads(raw)["payload"], validate=True))
    if (release["channel"], release["version"], release["status"]) != ("lab", "0.6.3", "accepted"):
        raise ValueError("Unexpected checkpoint")
    if not release["issued"] <= time.time() < release["expires"]:
        raise ValueError("Owner decision outside its validity period")
    if root.exists():
        verify_catalog(root, raw, release)
        return
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        stage = Path(temp) / "catalog"
        lane = stage / "lab"
        lane.mkdir(parents=True)
        shutil.copyfile(package, lane / "package.zip")
        (lane / "release.json").write_bytes(raw)
        verify_catalog(stage, raw, release)
        stage.rename(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("catalog", type=Path)
    args = parser.parse_args()
    prepare(args.package, args.catalog)
