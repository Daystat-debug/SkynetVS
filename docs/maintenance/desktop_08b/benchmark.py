"""Replay the same PCM with one isolated decoder per process. No commands execute."""
import audioop
import hashlib
import json
from pathlib import Path
import statistics
import time
import wave
from zipfile import ZipFile, ZIP_DEFLATED

import psutil

HERE = Path(__file__).resolve().parent


def prepare(folder, archive):
    with ZipFile(archive, "x", ZIP_DEFLATED) as out:
        for path in sorted(folder.glob("*.wav")):
            with wave.open(str(path)) as wav:
                assert wav.getnchannels() == 1 and wav.getsampwidth() == 2
                data = wav.readframes(wav.getnframes())
                pcm, _ = audioop.ratecv(data, 2, 1, wav.getframerate(), 16000, None)
                out.writestr(path.stem + ".pcm", pcm)


def words(s):
    return s.lower().replace("ё", "е").split()


def edits(a, b):
    row = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        nxt = [i]
        for j, y in enumerate(b, 1):
            nxt.append(min(row[j]+1, nxt[-1]+1, row[j-1]+(x != y)))
        row = nxt
    return row[-1]


def measure(path, archive, report):
    from vosk import Model, KaldiRecognizer, SetLogLevel
    SetLogLevel(-1)
    proc = psutil.Process()
    cpu = lambda: sum(proc.cpu_times()[:2])
    start = time.perf_counter()
    before = cpu()
    model = Model(str(path))
    load = time.perf_counter()-start
    load_cpu = cpu()-before
    phrases = json.loads((HERE / "phrases.json").read_bytes())
    rows = []
    with ZipFile(archive) as audio:
        for name in sorted(audio.namelist()):
            pcm = audio.read(name)
            reference = phrases[int(Path(name).stem.split("-")[1])]
            before = cpu()
            start = time.perf_counter()
            rec = KaldiRecognizer(model, 16000)
            output = []
            first = None
            # 2.5 seconds of captured silence to permit normal endpoint detection.
            data = pcm + bytes(80000)
            for i in range(0, len(data), 2048):
                if rec.AcceptWaveform(data[i:i+2048]):
                    text = json.loads(rec.Result())["text"]
                    if text:
                        output.append(text)
                        if first is None:
                            first = (min(i+2048,len(data))-len(pcm))/32000
            tail = json.loads(rec.FinalResult())["text"]
            if tail:
                output.append(tail)
            elapsed = time.perf_counter()-start
            text = " ".join(output)
            rows.append(dict(id=name, pcm_sha256=hashlib.sha256(pcm).hexdigest(),
                reference=reference, text=text, words=len(words(reference)), edits=edits(words(reference),words(text)),
                decode_s=elapsed, cpu_s=cpu()-before, audio_s=len(pcm)/32000, endpoint_after_file_s=first))
    endpoints = [r["endpoint_after_file_s"] for r in rows if r["endpoint_after_file_s"] is not None]
    summary = dict(n=len(rows), exact=sum(r["edits"]==0 for r in rows), edits=sum(r["edits"] for r in rows),
        words=sum(r["words"] for r in rows), load_s=load, load_cpu_s=load_cpu,
        decode_cpu_s=sum(r["cpu_s"] for r in rows), median_decode_s=statistics.median(r["decode_s"] for r in rows),
        median_endpoint_after_file_s=statistics.median(endpoints) if endpoints else None,
        endpoints=len(endpoints), peak_rss_bytes=proc.memory_info().peak_wset)
    report.write_text(json.dumps(dict(summary=summary, rows=rows),ensure_ascii=False,indent=2),encoding="utf8")


if __name__ == "__main__":
    import sys
    if sys.argv[1] == "prepare":
        prepare(*map(Path,sys.argv[2:]))
    else:
        measure(*map(Path,sys.argv[1:]))
