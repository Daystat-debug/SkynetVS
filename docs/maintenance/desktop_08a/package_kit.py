"""Validate all listening clips, then package the standalone local Lab kit."""
import hashlib
import json
from pathlib import Path
import re
import sys
import wave
import zipfile


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def package(root, out, receipt):
    listening = root / "Listening"
    clips = json.loads((listening/"samples.json").read_bytes())
    listed = set(re.findall(r'src="([^"]+)"',(listening/"index.html").read_text("utf8")))
    expected = {f"{c['code']}-{c['phrase']}.wav" for c in clips}
    assert listed == expected and len(clips)==len(expected)
    for clip in clips:
        path = listening/f"{clip['code']}-{clip['phrase']}.wav"
        assert digest(path) == clip["wav_sha256"]
        with wave.open(str(path),"rb") as w:
            assert w.getparams()[:3] == (1,2,48000)
            assert round(w.getnframes()/48000,3) == clip["seconds"]
    files = sorted(p for p in root.rglob("*") if p.is_file())
    names = {p.relative_to(root).as_posix() for p in files}
    with zipfile.ZipFile(out,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
        for path in files:
            archive.write(path,path.relative_to(root).as_posix())
    with zipfile.ZipFile(out) as archive:
        assert set(archive.namelist()) == names
        for path in files:
            with archive.open(path.relative_to(root).as_posix()) as f:
                assert hashlib.file_digest(f,"sha256").hexdigest() == digest(path)
    built = json.loads((root/"Desktop/_internal/desktop-build.json").read_bytes())
    results = dict(zip_sha256=digest(out),zip_bytes=out.stat().st_size,verified_files=len(files),
                   normalized_clips=len(clips),exe_sha256=digest(root/"Desktop/SkynetVS.exe"),
                   commit=built["commit"],tree=built["tree"])
    receipt.write_text(json.dumps(results,indent=2)+"\n","utf8")


if __name__=="__main__":
    package(*map(Path,sys.argv[1:]))
