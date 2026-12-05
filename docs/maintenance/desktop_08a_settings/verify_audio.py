"""Verify the bundled local producers using disposable WAVs and the exact installed lexicon."""
import audioop
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import wave

if __name__ == "__main__":
    src, app, samples, output = map(Path, sys.argv[1:])
    sys.path.insert(0,str(src.resolve()))
    from modules import desktop_voice as voice
    from modules.desktop_piper import PiperSupervisor
    from modules.desktop_pronunciation import phonemize
    samples.mkdir(exist_ok=True)
    pack = app / "_internal/voice"
    actual = subprocess.run([app/"SkynetVS.exe","--voice-phonemes"],input=voice.SAMPLE.encode(),
                            capture_output=True,timeout=5,check=True).stdout.decode()
    assert "nə svʲɪˈzʲi" in actual and not voice.PATTERN.search("при отсутствии связи")
    ids=json.loads((pack/"ruslan.onnx.json").read_bytes())["phoneme_id_map"]
    for c in "nə svʲɪˈzʲi":
        assert c in ids,c
    assert list(voice.segments("КАНАЛ НА  СВЯЗИ!"))[1][1]=="nə svʲɪˈzʲi"
    assert "&lt;" in voice.ssml('<x>') and "<x>" not in voice.ssml('<x>')
    sys._MEIPASS=str(pack.parent)
    sys.executable=str(app/"SkynetVS.exe")
    rows=[]
    with tempfile.TemporaryDirectory() as prof:
        engine=PiperSupervisor(threading.Event(),lambda *a,**kw:None,prof)
        for key in voice.voices():
            times=[]
            for rate,volume in ((100,85),(140,85),(100,0)):
                cfg=voice.Voice(key,rate,volume)
                voice.save(prof,cfg)
                assert voice.read(prof)==cfg
                path=samples/f"{key}.wav" if (rate,volume)==(100,85) else Path(prof)/"temp.wav"
                engine.synthesize({"text":voice.SAMPLE},path)
                with wave.open(str(path)) as f:
                    length=round(f.getnframes()/f.getframerate(),3)
                    rms=audioop.rms(f.readframes(f.getnframes()),2)
                assert (rms>0)==(volume>0)
                times.append(length)
                rows.append(dict(voice=key,speed=rate,volume=volume,seconds=length,rms=rms,
                                 sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            assert times[1]<times[0]
    output.write_text(json.dumps(dict(phrase=voice.SAMPLE,piper_input=actual,wavs=rows),
                                 ensure_ascii=False,indent=2)+"\n","utf8")
