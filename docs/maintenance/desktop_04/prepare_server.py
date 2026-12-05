"""Assemble a fresh, read-only catalog from the checkpoint and the exact delivered ZIPs."""
from pathlib import Path
import hashlib
import json
import shutil
import sys


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def prepare(source, preview, lab, out):
    qa=Path(__file__).resolve().parent
    if out.exists():
        raise FileExistsError(out)
    script=source/"server/desktop_updates/serve.py"
    checks=json.loads((qa/"server-check.json").read_bytes())
    if digest(script)!=checks["script_sha256"]:
        raise ValueError("Unexpected server script")
    for lane,archive in (("preview",preview),("lab",lab)):
        if digest(archive)!=checks[lane]["zip_sha256"]:
            raise ValueError("Unexpected ZIP for "+lane)
    out.mkdir(parents=True)
    shutil.copyfile(script,out/"serve.py")
    shutil.copyfile(qa/"serve-local.cmd",out/"serve-local.cmd")
    for lane,archive in (("preview",preview),("lab",lab)):
        folder=out/"catalog"/lane
        folder.mkdir(parents=True)
        shutil.copyfile(qa/"feeds"/(lane+".json"),folder/"release.json")
        shutil.copyfile(archive,folder/"package.zip")


if __name__=="__main__":
    prepare(*(Path(a).resolve() for a in sys.argv[1:]))
