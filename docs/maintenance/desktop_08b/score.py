"""Cross-check audio identity and derive corpus metrics from the raw transcripts."""
import hashlib
import json
from pathlib import Path
import statistics
import sys
from zipfile import ZipFile

from benchmark import words, edits


def load(folder,name):
    return json.loads((folder/name).read_bytes())


def run(src, models, folder):
    sys.path.insert(0,str(src.resolve()))
    from modules.desktop_assets import ASSETS
    from modules.desktop_vosk_pins import FILES
    from modules.desktop_vosk_store import version
    pins={k.removeprefix("models/model_small/"):v for k,v in ASSETS.items() if k.startswith("models/model_small/")}
    small=models/"model_small"
    assert {p.relative_to(small).as_posix() for p in small.rglob("*") if p.is_file()}==set(pins)
    for name,digest in pins.items():
        with (small/name).open("rb") as f:
            assert hashlib.file_digest(f,"sha256").hexdigest()==digest
    data={}
    with ZipFile(folder/"commands.zip") as archive:
        assert len(archive.namelist())==24
        for label in ("small","large"):
            result=load(folder,label+".json")
            data[label]=result["summary"]
            for row in result["rows"]:
                assert hashlib.sha256(archive.read(row["id"])).hexdigest()==row["pcm_sha256"]
    baseline=load(folder,"small.json")["rows"]
    ref={r["id"]:r["reference"] for r in baseline}
    stream=load(folder,"stream.json")
    rows=[r for r in stream["rows"] if r["case"] in ref]
    assert [r["case"] for r in rows]==list(ref)
    timings=[r for r in stream["input_seconds"] if r["case"] in ref]
    data["desktop_stream"]=dict(exact=sum(words(r["text"])==words(ref[r["case"]]) for r in rows),
        words=sum(len(words(s)) for s in ref.values()),
        edits=sum(edits(words(ref[r["case"]]),words(r["text"])) for r in rows),
        returned=len(rows), median_decode_s=statistics.median(r["wall_s"] for r in timings),
        parent_and_child_cpu_s=sum(r["parent_cpu_s"]+r["child_cpu_s"] for r in timings),
        parent_peak_rss_bytes=stream["parent_peak_rss_bytes"],
        child_peak_rss_bytes=max(r["child_peak_rss_bytes"] for r in timings),
        failures=[dict(id=r["case"],reference=ref[r["case"]],hypothesis=r["text"]) for r in rows if words(r["text"])!=words(ref[r["case"]])])
    previous=load(folder,"previous-stream.json")
    prevrows=[r for r in previous["rows"] if r["case"] in ref]
    assert [r["case"] for r in prevrows]==list(ref)
    times=[r for r in previous["timings"] if r["case"] in ref]
    data["previous_stream"]=dict(exact=sum(words(r["text"])==words(ref[r["case"]]) for r in prevrows),
        edits=sum(edits(words(ref[r["case"]]),words(r["text"])) for r in prevrows),words=sum(len(words(s)) for s in ref.values()),
        cpu_s=sum(r["cpu_s"] for r in times), median_decode_s=statistics.median(r["wall_s"] for r in times),
        peak_rss_bytes=previous["peak_rss_bytes"])
    data["changed_stream_answers"]=[dict(id=a["case"],previous=a["text"],candidate=b["text"]) for a,b in zip(prevrows,rows)
                                    if a["text"]!=b["text"]]
    paced=load(folder,"paced.json")
    assert len(paced)==8
    data["paced_median_s"]={label:statistics.median(r["elapsed_after_file_s"] for r in paced if r["mode"]==label)
                            for label in ("small","desktop")}
    data["assets"]=dict(small_files=len(pins),small_bytes=sum((small/name).stat().st_size for name in pins),
        large_files=len(FILES),large_bytes=sum(size for size,_ in FILES.values()),large_version=version(FILES))
    (folder/"summary.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),"utf8")

if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
