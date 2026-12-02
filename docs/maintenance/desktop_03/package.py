"""Pack only the independently built onedir folder. Verify every delivered byte."""
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def manifest(root):
    return {p.relative_to(root).as_posix():digest(p) for p in root.rglob("*") if p.is_file()}


def package(dist, delivered):
    files = manifest(dist)
    assert files == manifest(delivered)
    archive = delivered.with_suffix(".zip")
    with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=5) as z:
        for name in sorted(files):
            z.write(delivered/name, delivered.name+"/"+name)
    with ZipFile(archive) as z:
        assert len(z.infolist()) == len(files)
        for name, expected in files.items():
            with z.open(delivered.name+"/"+name) as member:
                assert hashlib.file_digest(member, "sha256").hexdigest() == expected
    return dict(exe_sha256=files["SkynetVS.exe"], zip_sha256=digest(archive),
                zip_bytes=archive.stat().st_size, files=len(files),
                equals_dist=True, every_archive_member_verified=True)


if __name__ == "__main__":
    print(json.dumps(package(*(Path(p).resolve() for p in sys.argv[1:])), indent=2))
