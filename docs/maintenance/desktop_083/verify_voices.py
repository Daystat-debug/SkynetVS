"""Render one phrase per choice. Edge preview failures must never produce a substitute sample."""
import audioop
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import wave

def exercise(source,app,samples,output):
    sys.path.insert(0,str(source))
    from modules import desktop_voice as voice
    from modules.desktop_piper import DesktopVoiceSupervisor
    from modules.desktop_speech import PhaseFailed
    from modules.desktop_winvoice import command
    import subprocess
    sys.frozen=True
    sys._MEIPASS=str(app/"_internal")
    sys.executable=str(app/"SkynetVS.exe")
    samples.mkdir(exist_ok=True)
    text="Привет! Скайнет на связи. Я готов помочь."
    phones=subprocess.run([sys.executable,"--voice-phonemes"],input=text.encode(),capture_output=True,check=True,timeout=5).stdout.decode()
    assert "svʲˈazʲɪ" in phones and "svʲɪˈzʲi" not in phones
    assert voice.edge_text("Я НА СВЯЗИ, проверка связи.")=="Я на свя́зи, проверка связи."
    assert "на свя́зи" in voice.edge_text(text)
    assert 'ph="nə svʲˈazʲɪ"' in voice.ssml(text)
    summary=dict(phrase=text,piper_ipa=phones,edge_input=voice.edge_text(text),voices={})
    with tempfile.TemporaryDirectory() as prof:
        events=[]
        engine=DesktopVoiceSupervisor(threading.Event(),lambda name,**data:events.append(dict(name=name,**data)),prof)
        assert voice.read(prof)==voice.Voice(voice.SVETLANA,100,85)
        # Exact pre-0.8.3 JSON (including levels) must survive first run and every read.
        settings=Path(prof)/"desktop-voice.json"
        for key in ("ruslan","pavel","irina"):
            raw=json.dumps(dict(voice=key,speed=119,volume=61)).encode()
            settings.write_bytes(raw)
            assert voice.read(prof)==voice.Voice(key,119,61) and settings.read_bytes()==raw
        for key,label in voice.voices().items():
            events.clear()
            token=voice.sample_choice.set(voice.Voice(key,100,85))
            try:
                suffix=engine.prepare()
                path=samples/(("svetlana" if key==voice.SVETLANA else key)+suffix)
                try:
                    engine.synthesize({"text":text},path)
                except PhaseFailed:
                    path.unlink(missing_ok=True)
                    if key!=voice.SVETLANA:raise
                    summary["voices"][key]=dict(rendered=False,events=list(events))
                    continue
                data=path.read_bytes()
                if suffix==".wav":
                    with wave.open(str(path)) as f:
                        assert audioop.rms(f.readframes(f.getnframes()),2)>0
                else:
                    assert engine.provider=="edge" and len(data)>1000 and not data.startswith(b"RIFF")
                summary["voices"][key]=dict(file=path.name,rendered=True,provider=engine.provider,
                    sha256=hashlib.sha256(data).hexdigest(),events=list(events))
            finally:
                voice.sample_choice.reset(token)
        assert settings.read_bytes()==raw
    output.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n","utf8")

if __name__=="__main__":
    exercise(*(Path(v).resolve() for v in sys.argv[1:]))
