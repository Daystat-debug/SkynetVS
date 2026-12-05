"""Measure elapsed time from the end of the prerecorded PCM to the returned text at 1x."""
import json
import os
from pathlib import Path
import sys
import threading
import time
from zipfile import ZipFile

from vosk import Model, KaldiRecognizer, SetLogLevel

HERE = Path(__file__).resolve().parent


def run(src, small, local, output):
    os.environ["LOCALAPPDATA"]=str(local)
    sys.path.insert(0,str(src))
    from modules.desktop_vosk import LargeDecoder
    SetLogLevel(-1)
    model = Model(str(small))
    rows = []
    with ZipFile(HERE/"commands.zip") as archive:
        for mode in ("small","desktop"):
            decoder = LargeDecoder(threading.Event(),16000) if mode=="desktop" else None
            try:
                if decoder:
                    assert decoder.state=="loading" and decoder.conn.poll(115)
                for name in ("irina-00.pcm","ruslan-04.pcm","irina-06.pcm","ruslan-07.pcm"):
                    pcm = archive.read(name)
                    data = pcm + bytes(80000)
                    rec = KaldiRecognizer(model,16000)
                    if decoder:
                        decoder.reset_segment()
                    start = time.perf_counter()
                    found=[]
                    for i in range(0,len(data),2048):
                        block=data[i:i+2048]
                        due=start+(i+len(block))/32000
                        time.sleep(max(0,due-time.perf_counter()))
                        final=rec.AcceptWaveform(block)
                        text=json.loads(rec.Result())["text"] if final else ""
                        if decoder:
                            text=decoder.frame(block,final,text)
                        if text:
                            found.append(dict(text=text,elapsed_after_file_s=time.perf_counter()-start-len(pcm)/32000))
                    assert len(found)==1 and (not decoder or decoder.state=="ready")
                    rows.append(dict(mode=mode,id=name,**found[0]))
                    output.write_text(json.dumps(rows,ensure_ascii=False,indent=2),"utf8")
            finally:
                if decoder:
                    decoder.close()


if __name__=="__main__":
    run(*[Path(p).resolve() for p in sys.argv[1:]])
