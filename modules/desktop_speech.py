"""Interruptible I/O budgets for the packaged Desktop speech path (Windows)."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from modules.speech_io import SpeechOutputError


class SpeechCancelled(SpeechOutputError):
    """The host is stopping. Never start another voice or repeat an action."""


class PhaseFailed(SpeechOutputError):
    pass


def render():
    """Only stdin carries text, only stdout carries audio. No profile or runtime startup."""
    import edge_tts

    async def stream(request):
        voice = edge_tts.Communicate(**request,connect_timeout=5,receive_timeout=8)
        size = 0
        async for message in voice.stream():
            if message["type"]=="audio":
                audio=message["data"]
                size+=len(audio)
                if size>16*1024*1024:
                    raise ValueError("audio budget")
                sys.stdout.buffer.write(audio)
        sys.stdout.buffer.flush()
        if not size:
            raise ValueError("empty audio")

    try:
        raw=sys.stdin.buffer.read(256*1024+1)
        if len(raw)>256*1024:
            raise ValueError("text budget")
        request=json.loads(raw)
        if set(request)!={"text","voice","rate","volume","pitch"} or not all(isinstance(s,str) for s in request.values()):
            raise ValueError("invalid request")
        asyncio.run(stream(request))
        return 0
    except Exception as error:
        # Never put the spoken text, proxy details or user paths in diagnostics.
        sys.stderr.write(type(error).__name__)
        return 1


class SpeechSupervisor:
    def __init__(self,stopping,event):
        self.stopping=stopping
        self.event=event

    def ensure_running(self):
        if self.stopping.is_set():
            raise SpeechCancelled("Озвучивание отменено при завершении.")

    def wait(self,proc,phase,budget):
        start=time.monotonic()
        outcome="failed"
        self.event("speech_phase_started",phase=phase,budget_s=budget)
        try:
            while True:
                self.ensure_running()
                code=proc.poll()
                if code is not None:
                    if code:
                        raise PhaseFailed("Ошибка речевого процесса.")
                    outcome="completed"
                    return code
                left=budget-(time.monotonic()-start)
                if left<=0:
                    outcome="timeout"
                    raise PhaseFailed("Истекло время ожидания речевой операции.")
                self.stopping.wait(min(left,.05))
        except SpeechCancelled:
            outcome="cancelled"
            raise
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
            self.event("speech_phase_finished",phase=phase,outcome=outcome,
                       elapsed_ms=round((time.monotonic()-start)*1000))

    def synthesize(self,request,path):
        self.ensure_running()
        data=json.dumps(request,ensure_ascii=False).encode("utf8")
        if len(data)>256*1024:
            raise PhaseFailed("Текст превышает бюджет озвучивания.")
        args=([sys.executable,"--speech-render"] if getattr(sys,"frozen",False)
              else [sys.executable,"-B","-m","modules.desktop_speech"])
        with tempfile.TemporaryFile() as inp, tempfile.TemporaryFile() as err, open(path,"wb") as out:
            inp.write(data)
            inp.seek(0)
            proc=subprocess.Popen(args,stdin=inp,stdout=out,stderr=err,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                self.wait(proc,"edge_synthesis",12)
            except PhaseFailed:
                err.seek(0)
                label=err.read(80).decode("ascii","ignore")
                if label.isidentifier():
                    self.event("speech_provider_failed",provider="edge",cause=label)
                raise
            if not out.tell():
                raise PhaseFailed("Провайдер вернул пустой звук.")

    @staticmethod
    def media_budget(path):
        # The current provider format is 48 kbit/s MP3. Allow for startup and decoder overhead.
        return min(120,max(10,6+Path(path).stat().st_size/6000))


if __name__=="__main__":
    sys.exit(render())
