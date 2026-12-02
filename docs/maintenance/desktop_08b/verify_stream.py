"""Real native models+listen_phrases. Replace only the acoustic input device with ordered PCM."""
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch
from zipfile import ZipFile

import psutil

HERE = Path(__file__).resolve().parent


def run(src, small, local, output):
    os.environ["LOCALAPPDATA"] = str(local.resolve())
    sys.path.insert(0,str(src.resolve()))
    import modules.stt_vosk as stt_module
    from modules.desktop_vosk_store import store
    from vosk import SetLogLevel
    SetLogLevel(-1)
    assert (store()/"active.json").is_file()
    stt = stt_module.VoskSTT(str(small))
    stt.desktop_large_enabled = True
    with ZipFile(HERE/"commands.zip") as archive:
        cases = [(n,archive.read(n)) for n in sorted(archive.namelist())]
    cases = [("warmup",cases[0][1]), *cases, ("silence", bytes(96000)), ("failure",cases[0][1]), ("fallback",cases[1][1])]
    current = {}
    seen = []
    measurements = []
    proc = psutil.Process()
    decoder = None

    def chunks():
        nonlocal decoder
        for index,(name,pcm) in enumerate(cases):
            current.update(name=name)
            data = pcm + bytes(80000)
            begin = time.perf_counter()
            child = psutil.Process(decoder.proc.pid) if decoder and decoder.proc.is_alive() else None
            before_cpu = sum(proc.cpu_times()[:2])
            before_child = sum(child.cpu_times()[:2]) if child else None
            for pos in range(0,len(data),2048):
                if index == 0 and 8192 < pos < 16384:
                    continue
                if index == 0 and pos == 8192:
                    # Four blocks already accepted by small; finish loading in the middle.
                    decoder = stt.desktop_decoder
                    assert decoder.state == "loading" and not decoder.fresh
                    for offset in range(8192,16384,2048):
                        callback(data[offset:offset+2048],1024,None,None)
                    assert stt._q.qsize() == 4
                    assert decoder.conn.poll(115)
                    yield
                    continue
                if name == "failure" and pos == 8192:
                    assert decoder.using
                    decoder.proc.kill()
                    decoder.proc.join(2)
                block = data[pos:pos+2048]
                current["endpoint_after_file_s"] = (pos+len(block)-len(pcm))/32000
                callback(block,len(block)//2,None,None)
                yield
            measurements.append(dict(case=name, wall_s=time.perf_counter()-begin,
                parent_cpu_s=sum(proc.cpu_times()[:2])-before_cpu,
                child_cpu_s=sum(child.cpu_times()[:2])-before_child if child and child.is_running() else None,
                child_peak_rss_bytes=child.memory_info().peak_wset if child and child.is_running() else None))
        stt.close_input()
        yield

    class Device:
        def __init__(self, **kw):
            nonlocal callback
            callback = kw["callback"]
        def __enter__(self):
            return self
        def __exit__(self,*args):
            pass

    callback = None
    blocks = chunks()
    original = stt._q.get
    def advance(**kwargs):
        if kwargs.get("block") is False:
            return original(**kwargs)
        if stt._q.empty():
            next(blocks)
        return original(**kwargs)

    with patch.object(stt_module.sd, "RawInputStream", Device), patch.object(stt._q, "get", side_effect=advance):
        for phrase in stt.listen_phrases():
            decoder = stt.desktop_decoder
            seen.append(dict(case=current["name"], text=phrase, endpoint_after_file_s=current['endpoint_after_file_s'], state=decoder.state, using=decoder.using))
    output.write_text(json.dumps(dict(rows=seen, input_seconds=measurements,
        parent_peak_rss_bytes=proc.memory_info().peak_wset), ensure_ascii=False, indent=2),"utf8")
    assert [r["case"] for r in seen] == [n for n,_ in cases if n != "silence"], seen
    assert seen[0]["text"] == "открой блокнот" and not seen[0]["using"]
    assert all(r["using"] for r in seen[1:-2])
    baseline = json.loads((HERE/"small.json").read_bytes())["rows"]
    assert [r["text"] for r in seen[-2:]] == [r["text"] for r in baseline[:2]], seen[-2:]
    assert all(r["state"].startswith("failed:") for r in seen[-2:])
    assert not decoder.proc.is_alive()


if __name__ == "__main__":
    run(*map(Path,sys.argv[1:]))
