"""Audio I/O independent of the action layer. No audio persistence for microphone input."""
import io
import json
from pathlib import Path
import queue
from contextlib import closing
import subprocess
import tempfile
import threading
import time
import wave
from xml.sax.saxutils import escape

from .profile import check
from .voice import interruption
from .winvoice import command


def input_devices():
    import sounddevice as sd
    systems = sd.query_hostapis()
    return [(i,d["name"]+" · "+systems[d["hostapi"]]["name"]) for i,d in enumerate(sd.query_devices())
            if d["max_input_channels"]>0]


def resolve(name):
    if not name:
        return None
    ids = [index for index,title in input_devices() if title==name]
    check(len(ids)==1,"missing_or_ambiguous_device")
    return ids[0]


def blocks(seconds,cancel,device=None):
    import sounddevice as sd
    check(0<seconds<=9,"duration")
    chunks = queue.Queue(maxsize=100)
    def feed(data,frames,timing,status):
        if chunks.full():
            overflow.set()
            raise sd.CallbackAbort()
        chunks.put_nowait(None if status else bytes(data))
    n = int(seconds*16000)*2
    size = 0
    overflow = threading.Event()
    with sd.RawInputStream(device=device,samplerate=16000,channels=1,dtype="int16",
                           blocksize=800,callback=feed):
        end = time.monotonic()+seconds
        while size<n and time.monotonic()<end:
            check(not cancel.is_set(),"cancelled")
            try:
                block = chunks.get(timeout=0.05)
            except queue.Empty:
                continue
            check(block is not None,"input_overrun")
            check(not overflow.is_set(),"input_overrun")
            data = block[:n-size]
            size += len(data)
            yield data
    check(size>=3200 and not overflow.is_set(),"no_input")


def capture(seconds,cancel,device=None):
    return b"".join(blocks(seconds,cancel,device))


class Speech:
    def __init__(self,assets):
        self.assets = assets
        self.model = self.name = None

    def load(self,name):
        import vosk
        if name!=self.name:
            vosk.SetLogLevel(-1)
            if name=="large":
                import psutil
                check(psutil.virtual_memory().available>=9.5*1024**3,"large_model_memory")
            path = self.assets.get(name)
            self.model = vosk.Model(str(path))
            self.name = name

    def transcribe(self,frames):
        import vosk
        rec = vosk.KaldiRecognizer(self.model,16000)
        pieces = []
        for start in range(0,len(frames),3200):
            if rec.AcceptWaveform(frames[start:start+3200]):
                pieces.append(json.loads(rec.Result())["text"])
        pieces.append(json.loads(rec.FinalResult())["text"])
        return " ".join(v for v in pieces if v).strip()

    def utterance(self,chunks,stop_only=False):
        """End on a Vosk endpoint. No partial hypothesis can request an action."""
        import vosk
        rec = vosk.KaldiRecognizer(self.model,16000)
        for block in chunks:
            if rec.AcceptWaveform(block):
                text = json.loads(rec.Result())["text"].strip()
                if text and (not stop_only or interruption(text)):
                    return text
        return json.loads(rec.FinalResult())["text"].strip()

    def hear(self,options,cancel):
        self.load(options["model"])
        check(not cancel.is_set(),"cancelled")
        device = resolve(options["device"])
        with closing(blocks(options["seconds"],cancel,device)) as stream:
            text = self.utterance(stream)
        check(device==resolve(options["device"]) and not cancel.is_set(),"changed")
        return text

    def speak(self,text,options,cancel):
        if not options.get("interrupt"):
            return self.play(text,options,cancel)
        # This reader holds neither Host nor the voice proposal channel.
        # It can only cancel this playback. The microphone closes before normal listening resumes.
        finished = threading.Event()
        errors = []
        def monitor():
            try:
                device = resolve(options["device"])
                while not finished.is_set() and not cancel.is_set():
                    with closing(blocks(5,finished,device)) as stream:
                        signal = self.utterance(stream,stop_only=True)
                    if interruption(signal) and not finished.is_set():
                        cancel.set()
            except Exception:
                if not finished.is_set():
                    errors.append("monitor")
        check(self.name==options["model"],"model_not_loaded")
        reader = threading.Thread(target=monitor,daemon=True)
        reader.start()
        try:
            ok = self.play(text,options,cancel)
        finally:
            finished.set()
            reader.join()
        check(not errors,"monitor_unavailable")
        return ok

    def render(self,text,voice,speed=100):
        check(1<=len(text)<=400 and 70<=speed<=150,"speech_size")
        if voice=="ruslan":
            folder = self.assets.get("piper")
            with tempfile.TemporaryDirectory() as work:
                path = Path(work)/"reply.wav"
                args = [folder/"piper.exe","-q","-m",folder/"ruslan.onnx","--espeak_data",
                        folder/"espeak-ng-data","--length_scale",str(100/speed),"-f",path]
                subprocess.run(args,cwd=folder,input=(text+"\n").encode(),capture_output=True,timeout=12,
                               check=True,creationflags=subprocess.CREATE_NO_WINDOW)
                data = path.read_bytes()
        else:
            token = {"irina":"MSTTS_V110_ruRU_IrinaM","pavel":"MSTTS_V110_ruRU_PavelM"}[voice]
            src = '<speak version="1.0" xml:lang="ru-RU" xmlns="http://www.w3.org/2001/10/synthesis">'
            payload = dict(token=token,speed=speed,ssml=src+escape(text)+"</speak>")
            data = subprocess.run(command(),input=json.dumps(payload).encode(),capture_output=True,
                                  check=True,timeout=14,creationflags=subprocess.CREATE_NO_WINDOW).stdout
        check(len(data)<=16777216 and data.startswith(b"RIFF"),"synthesis")
        return data

    def online(self,text,options,cancel):
        import asyncio
        import ctypes
        import edge_tts
        import secrets
        check(options.get("online_once") and options["network"] and len(text)<=400,"online_consent")
        with tempfile.TemporaryDirectory() as work:
            output = Path(work)/"reply.mp3"
            async def generate():
                tts = edge_tts.Communicate(text,voice="ru-RU-SvetlanaNeural",
                    rate=f"{options['speed']-100:+d}%",volume=f"{options['gain']-100:+d}%")
                await asyncio.wait_for(tts.save(str(output)),12)
            asyncio.run(generate())
            check(0<output.stat().st_size<=5000000 and '"' not in str(output),"speech_file")
            send = ctypes.windll.winmm.mciSendStringW
            name = "voice"+secrets.token_hex(5)
            check(send(f'open "{output}" type mpegvideo alias {name}',None,0,None)==0,"mp3")
            try:
                if cancel.is_set():
                    return False
                check(send("play "+name,None,0,None)==0,"play")
                end = time.monotonic()+60
                while not cancel.wait(0.1) and time.monotonic()<end:
                    state = ctypes.create_unicode_buffer(50)
                    check(send(f"status {name} mode",state,len(state),None)==0,"playback")
                    if state.value=="stopped":
                        return True
                return False
            finally:
                send("close "+name,None,0,None)

    def play(self,text,options,cancel):
        if options["voice"]=="edge":
            if options.get("online_once") and options.get("network"):
                try:
                    return self.online(text,options,cancel)
                except Exception:
                    if cancel.is_set():
                        return False
            options = dict(options,voice="ruslan")
        import sounddevice as sd
        import array
        data = self.render(text,options["voice"],options["speed"])
        with wave.open(io.BytesIO(data),"rb") as wav:
            check(wav.getsampwidth()==2 and wav.getnchannels()==1,"pcm")
            rate = wav.getframerate()
            with sd.RawOutputStream(samplerate=rate,channels=1,dtype="int16") as out:
                while not cancel.is_set() and (raw:=wav.readframes(rate//20)):
                    samples = array.array("h",raw)
                    out.write(array.array("h",(int(s*options["gain"]/100) for s in samples)))
        return not cancel.is_set()
