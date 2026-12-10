"""Verify the frozen local ZIP and delta against the checkpoint and both Git pins."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
CORE = "ce802a464bc41929b9256efd7c18ab61a9383c1c"
DESKTOP = "30516bb093f3775066a381fbace5c5a6544d65f7"
CHAT = "a060e117c08fbc072749280cf212c3072c7a9445"


def git(*args):
    return subprocess.check_output(["git","-C",PROJECT,*args])


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("delivery", type=Path)
args = parser.parse_args()
r = json.loads((HERE/"delivery.json").read_bytes())
files = json.loads(gzip.decompress((HERE/"files.json.gz").read_bytes()))
core_files = json.loads(git("show",CHAT+":tools/cognitive_lab_chat/core-files.json"))
assert digest(HERE/"files.json.gz") == r["files_sha256"]
for name, size, sha in [(r["zip"], r["bytes"], r["sha256"]), (r["delta"], r["delta_bytes"], r["delta_sha256"])]:
    path = args.delivery/name
    assert path.stat().st_size == size and digest(path) == sha
with ZipFile(args.delivery/r["zip"]) as z:
    prefix = "SkynetVS/"
    internal = prefix+"_internal/"
    cc = internal+"cognitive/"
    assert len(files) == len(z.infolist()) == r["members"]
    assert set(z.namelist()) == {prefix + name for name in files}
    for path, entry in files.items():
        name = prefix + path
        with z.open(name) as stream:
            assert z.getinfo(name).file_size == entry["size"]
            assert hashlib.file_digest(stream, "sha256").hexdigest() == entry["sha256"]
    assert sum(i.file_size for i in z.infolist()) == r["uncompressed"]
    for path, sha in core_files.items():
        data = z.read(cc+"core/"+path)
        assert hashlib.sha256(data).hexdigest() == sha and data == git("show", CORE+":"+path)
    assert z.read(cc+"profile.json") == git("show",CHAT+":tools/cognitive_lab_chat/profile.json")
    profile = json.loads(z.read(cc+"profile.json"))
    assert profile["commit"] == DESKTOP
    for name, oid in profile["manifest"].items():
        assert git("rev-parse",DESKTOP+":"+name).decode().strip()==oid
    assert json.loads(z.read(internal+"desktop-build.json")) == r["build"]
    assert files["SkynetVS.exe"]["sha256"] == r["exe_sha256"]
    for name, sha in r["build"]["sha256"].items():
        assert files["_internal/"+name]["sha256"] == sha
assert r["build"]["version"] == "Desktop Preview 0.8.9"
updates = json.loads((HERE/"updates.json").read_bytes())
assert [slot["active"] for slot in updates["slots"]] == [r["base_sha256"],r["sha256"]]*2
assert updates["retained"]["turns"] == 7 and updates["retained"]["visible_after_reinstall"]
assert updates["transport"]["zip_sha256"] == r["sha256"]
assert updates["transport"]["bytes_received"] == r["delta_bytes"]
accepted = json.loads(gzip.decompress(git("show",CHAT+":docs/maintenance/cognitive_lab_chat_01/ui-cli.json.gz")))
portable = json.loads((HERE/"portable.json").read_bytes())
assert set(portable) == set(accepted["cases"])
for name, row in portable.items():
    assert row["stdout_sha256"] == accepted["cases"][name]["cli_stdout_sha256"]
checks = json.loads(gzip.decompress((HERE/"chat-voice.json.gz").read_bytes()))
for label in ("after_refusal","during_cancelled","during_timeout","after_technical_error"):
    assert checks[label]["png_delta"] == 1 and checks[label]["scene"] == "#204060"
    assert any(e["kind"] == "speech_playback_completed" for e in checks[label]["events"])
assert checks["cancelled"]["terminated"] and checks["timeout"]["terminated"]
assert checks["technical_error"]["exit_code"] != 0
assert checks["recovered_proof"]["proof"]["state"] == "proved"
print(f'Verified ZIP, delta, {len(files)} members, {len(core_files)} Core files, voice and update evidence.')
