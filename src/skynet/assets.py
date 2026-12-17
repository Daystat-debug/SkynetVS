"""Verified inputs shared by source and frozen builds."""
import hashlib
import json
from pathlib import Path
import sys


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def tree(path):
    if path.is_file():
        return sha(path)
    files = {}
    for p in path.rglob("*"):
        if p.is_symlink() or p.is_junction():
            raise ValueError("linked model")
        if p.is_file():
            files[p.relative_to(path).as_posix()] = sha(p)
    if not files:
        raise ValueError("empty model")
    return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()


def verified(root,meta):
    path = root/meta["path"]
    if (path.resolve()!=path or not path.is_relative_to(root) or ".." in path.parts
            or tree(path)!=meta["sha256"]):
        raise ValueError("resource integrity: "+meta["path"])
    return path


class Assets:
    def __init__(self,root,*,stand=None):
        from .vosk_pack import Pack
        candidate = Path(root)
        if not candidate.exists() and candidate.name=="assets":
            internal = candidate.parent/"_internal"/"assets"
            if internal.exists():
                candidate = internal
        self.root = candidate.resolve(strict=True)
        default_stand = self.root.parent.parent if self.root.parent.name=="_internal" else self.root.parent
        self.pack = Pack(stand or default_stand)
        self.index = json.loads(Path(__file__).with_name("resources.json").read_bytes())

    def get(self,name):
        if name=="large":
            return self.pack.verify()
        return verified(self.root,self.index[name])
