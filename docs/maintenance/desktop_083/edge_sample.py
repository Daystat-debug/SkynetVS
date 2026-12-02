"""Bounded independent attempts on the synthetic acceptance phrase; no runtime retry policy."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

if __name__=="__main__":
    src,exe,out,report=map(Path,sys.argv[1:])
    sys.path.insert(0,str(src.resolve()))
    from modules.desktop_voice import edge_text, SVETLANA
    text=edge_text("Привет! Скайнет на связи. Я готов помочь.")
    payload=json.dumps(dict(text=text,voice=SVETLANA,rate="+0%",volume="-15%",pitch="+0Hz")).encode()
    records=[]
    for attempt in range(1,5):
        start=time.monotonic()
        try:
            proc=subprocess.run([exe,"--speech-render"],input=payload,capture_output=True,timeout=12,
                                creationflags=subprocess.CREATE_NO_WINDOW)
            ok=proc.returncode==0 and len(proc.stdout)>1000 and not proc.stdout.startswith(b"RIFF")
            row=dict(ok=ok,cause=None if ok else proc.stderr.decode("ascii","ignore")[:60])
            if ok:
                out.write_bytes(proc.stdout)
                row["sha256"]=hashlib.sha256(proc.stdout).hexdigest()
        except subprocess.TimeoutExpired:
            row=dict(ok=False,cause="timeout")
        records.append(dict(row,attempt=attempt,seconds=round(time.monotonic()-start,3)))
        report.write_text(json.dumps(dict(text=text,voice=SVETLANA,attempts=records),ensure_ascii=False,indent=2)+"\n","utf8")
        if row["ok"]: break
