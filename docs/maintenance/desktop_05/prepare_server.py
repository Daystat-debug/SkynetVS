"""Recreate the two loopback channels using only previously signed public artifacts."""
from pathlib import Path
import hashlib
import json
import shutil
import sys


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(source, preview_zip, lab_zip, destination):
    here = Path(__file__).resolve().parent
    old = here.parent / "desktop_04"
    expected = json.loads((old/"server-check.json").read_bytes())
    script = source/"server/desktop_updates/serve.py"
    canonical = script.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(canonical).hexdigest() != expected["script_sha256"]:
        raise ValueError("Unexpected server script")
    if digest(preview_zip) != expected["preview"]["zip_sha256"]:
        raise ValueError("Unexpected Preview package")
    if digest(lab_zip) != json.loads((here/"fixture-distribution.json").read_bytes())["zip_sha256"]:
        raise ValueError("Unexpected Lab package")
    destination.mkdir(parents=True, exist_ok=False)
    (destination/"serve.py").write_bytes(canonical.replace(b"\n", b"\r\n"))
    shutil.copyfile(old/"serve-local.cmd", destination/"serve-local.cmd")
    for lane, archive, manifest in (("preview", preview_zip, old/"feeds/preview.json"),
                                    ("lab", lab_zip, here/"feeds/lab.json")):
        folder = destination/"catalog"/lane
        folder.mkdir(parents=True)
        shutil.copyfile(manifest, folder/"release.json")
        shutil.copyfile(archive, folder/"package.zip")


if __name__ == "__main__":
    prepare(*(Path(a).resolve() for a in sys.argv[1:]))
