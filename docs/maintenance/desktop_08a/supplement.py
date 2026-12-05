"""Fetch only a missing listening clip using the original frozen renderer and its deadline."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

if __name__ == "__main__":
    exe, out = map(Path, sys.argv[1:])
    out.mkdir(exist_ok=True)
    records = []
    data = json.dumps(dict(text="В списке 12 напоминаний. Следующее — в 18:45. Показать остальные?",
                           voice="ru-RU-SvetlanaNeural",rate="+0%",volume="+20%",pitch="+0Hz")).encode()
    for attempt in range(1,5):
        dest = out / f"edge-3-{attempt}.mp3"
        start = time.perf_counter()
        try:
            completed = subprocess.run([exe,"--speech-render"],input=data,capture_output=True,timeout=12,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            ok = completed.returncode==0 and bool(completed.stdout)
            result = dict(code=completed.returncode,timeout=False)
            if ok:
                dest.write_bytes(completed.stdout)
        except subprocess.TimeoutExpired:
            ok = False
            result = dict(code=-1,timeout=True)
        result["wall_s"] = round(time.perf_counter()-start,3)
        row = dict(engine="edge",phrase=3,repeat=attempt,synthesis=result)
        if ok:
            row["sample_sha256"] = hashlib.sha256(dest.read_bytes()).hexdigest()
        records.append(row)
        (out/"measurements.json").write_text(json.dumps(records,indent=2)+"\n","utf8")
        if ok:
            break
