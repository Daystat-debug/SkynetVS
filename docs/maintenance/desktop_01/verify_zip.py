"""Create and verify a local ZIP; refuse an existing archive or a modified delivery."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile


def contents(path):
    return {f.relative_to(path).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in path.rglob("*") if f.is_file()}


def package(directory, dist):
    files = contents(directory)
    assert files == contents(dist)
    archive = directory.with_suffix(".zip")
    with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=5) as z:
        for name in sorted(files):
            z.write(directory/name, directory.name+"/"+name)
    with tempfile.TemporaryDirectory() as testdir, ZipFile(archive) as z:
        root = Path(testdir)
        z.extractall(root)
        assert contents(root/directory.name) == files
        app = root/directory.name
        (app/"_internal/data/say_templates.json").write_bytes(b"{}")
        trial = subprocess.run([app/"SkynetVS.exe","--profile",root/"profile","--probe","reminder"],
                               cwd=root,capture_output=True,timeout=30)
        assert trial.returncode == 1 and b"data/say_templates.json" in trial.stderr and not (root/"profile").exists()
    return dict(exe_sha256=files["SkynetVS.exe"], zip_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                zip_bytes=archive.stat().st_size, files=len(files), all_members_verified=True,
                onedir_equals_dist=True, altered_resource_refused_before_profile_creation=True)


if __name__ == "__main__":
    print(json.dumps(package(*(Path(p).resolve() for p in sys.argv[1:])), indent=2))
