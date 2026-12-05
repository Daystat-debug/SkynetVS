"""Audit final evidence and immutable local delivery bytes."""
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

here=Path(__file__).resolve().parent
def read(name):
    return json.loads((here/name).read_bytes())
def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

d=read("delivery.json")
folder=Path(sys.argv[1]) if len(sys.argv)>1 else Path(d["directory"])
for name,size,digest in [(d["zip"],d["bytes"],d["sha256"]),(d["delta"],d["delta_bytes"],d["delta_sha256"])]:
    path=folder/name
    assert path.stat().st_size==size and sha(path)==digest
assert d["source_tree"]=="b4bb9fdca23390362b52de0a6083f636db50e0d8"
assert d["model_sha256"]=="4f02349ec86c5095494984c423aa89889a32334039c185f43972af04f9dc8f9e"
with ZipFile(folder/d["zip"]) as z:
    internal="SkynetVS/_internal/"
    build=json.loads(z.read(internal+"desktop-build.json"))
    assert (build["tree"],build["commit"],build["channel"])==(d["source_tree"],d["source_commit"],"lab")
    assert hashlib.sha256(z.read(internal+"models/nlu_intent.joblib")).hexdigest()==d["model_sha256"]
    assert hashlib.sha256(z.read("SkynetVS/SkynetVS.exe")).hexdigest()==d["exe_sha256"]
exact=read("exact.json")
assert exact["pass"] and exact["manager_exit"]==0 and exact["ready"]["active_input"]
assert exact["exe_sha256"]==d["exe_sha256"]
rows=exact["commands"]
assert [r["png_delta"] for r in rows]==[0,0,1,1,0,0,0,0]
assert [bool(r["recorder_pids"]) for r in rows]==[False]*4+[True,False,True,False]
assert all(r["result"]=="Команда не распознана" for r in rows[:2])
assert all(r["image"]["center"]=="#204060" for r in rows[2:4])
assert all(any(e["kind"]=="speech_playback_completed" for e in r["timeline"]) for r in rows)
for r in rows:
    rendered = [e for e in r["timeline"] if e["kind"] in ("edge_voice_rendered","local_voice_rendered")]
    assert len(rendered)==1
    settings=r["selected"]
    assert (rendered[0]["speed"],rendered[0]["volume"])==(settings["speed"],settings["volume"])
    if rendered[0]["voice"]!=settings["voice"]:
        assert rendered[0]["voice"]=="ruslan"
        assert any(e["kind"]=="speech_provider_failed" and e.get("cause")=="NoAudioReceived" for e in r["timeline"])
        assert any(e["kind"]=="speech_fallback" for e in r["timeline"])
events=[json.loads(line) for line in (here/"runtime.jsonl").read_bytes().splitlines()]
assert [e["text"] for e in events if e["kind"]=="nlu"]==[r["command"] for r in rows]
media=read("media.json")
assert {r["sha256"] for r in media}=={r["closed_media"]["sha256"] for r in rows if "closed_media" in r}
assert all(r["decoded_audio_seconds"]>1 and r["peak_440Hz_dbfs"]>-65 for r in media)
assert any(r.get("neutral_scene_frames",0)>0 for r in media)
play=read("playback.json")
assert {r["file"] for r in play}=={r["file"] for r in media}
assert all(r["played_seconds"]>=1.5 and r["has_audio"] for r in play)
slots=read("slots.json")
assert slots["active"]["package"]==d["sha256"] and slots["active"]["ready"]
assert slots["previous"]["package"]==d["base_sha256"] and slots["previous"]["ready"]
assert slots["reconstructed_zip"]==dict(bytes=d["bytes"],sha256=d["sha256"])
print("Verified exact ZIP, delta, model, EXE, voice commands, local media and slots.")
