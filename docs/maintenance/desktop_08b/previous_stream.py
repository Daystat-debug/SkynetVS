"""Run the accepted 0.8.3 listener on the identical continuous stream used by verify_stream.py."""
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch
from zipfile import ZipFile
import psutil

HERE=Path(__file__).resolve().parent


def run(src,small,output):
    import subprocess
    assert subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=src,text=True).strip()=="d329fc095f9011e93bc721c282aae1d70f94bd4e"
    sys.path.insert(0,str(src.resolve()))
    import modules.stt_vosk as stt_module
    from vosk import SetLogLevel
    SetLogLevel(-1)
    proc=psutil.Process()
    stt=stt_module.VoskSTT(str(small))
    with ZipFile(HERE/"commands.zip") as archive:
        cases=[(n,archive.read(n)) for n in sorted(archive.namelist())]
    cases=[("warmup",cases[0][1]),*cases,("silence",bytes(96000)),("failure",cases[0][1]),("fallback",cases[1][1])]
    current={}
    rows=[]
    timings=[]
    def blocks():
        for name,pcm in cases:
            current["case"]=name
            data=pcm+bytes(80000)
            start=time.perf_counter()
            cpu=sum(proc.cpu_times()[:2])
            for i in range(0,len(data),2048):
                callback(data[i:i+2048],len(data[i:i+2048])//2,None,None)
                yield
            timings.append(dict(case=name,wall_s=time.perf_counter()-start,cpu_s=sum(proc.cpu_times()[:2])-cpu))
        stt.close_input()
        yield
    feeder=blocks()
    original=stt._q.get
    def advance(**kwargs):
        if kwargs.get("block") is not False:
            next(feeder)
        return original(**kwargs)
    callback=None
    class Device:
        def __init__(self,**kw):
            nonlocal callback
            callback=kw["callback"]
        def __enter__(self):
            return self
        def __exit__(self,*args):
            pass
    with patch.object(stt_module.sd,"RawInputStream",Device),patch.object(stt._q,"get",side_effect=advance):
        for phrase in stt.listen_phrases():
            rows.append(dict(case=current["case"], text=phrase))
    assert [r["case"] for r in rows]==[n for n,_ in cases if n!="silence"]
    output.write_text(json.dumps(dict(rows=rows,timings=timings,peak_rss_bytes=proc.memory_info().peak_wset),ensure_ascii=False,indent=2),"utf8")

if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
