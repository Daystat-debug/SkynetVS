"""Check whether the Windows renderer really distinguishes two stress prescriptions."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import wave

if __name__=="__main__":
    src,output=map(Path,sys.argv[1:])
    sys.path.insert(0,str(src.resolve()))
    from modules.desktop_voice import WINDOWS, ssml
    from modules.desktop_winvoice import command
    rows=[]
    for key,(token,_) in WINDOWS.items():
        measurements=[]
        for ipa in ("nə svʲɪˈzʲi","nə svʲɪˈzʲi","nə svʲˈazʲɪ"):
            markup=ssml("На связи.").replace("nə svʲɪˈzʲi",ipa)
            data=json.dumps(dict(token=token,speed=100,ssml=markup)).encode()
            raw=subprocess.run(command(),input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                               check=True,timeout=12).stdout
            with wave.open(io.BytesIO(raw)) as wav:
                frames=wav.readframes(wav.getnframes())
            measurements.append(dict(ipa=ipa,pcm_sha256=hashlib.sha256(frames).hexdigest(),
                                     frames=len(frames)//2))
        assert measurements[0]==measurements[1] and measurements[1]["pcm_sha256"]!=measurements[2]["pcm_sha256"]
        rows.append(dict(voice=key,measurements=measurements))
    output.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n","utf8")
