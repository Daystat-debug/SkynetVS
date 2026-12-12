"""Optional local second opinion. One child, fixed model, byte-only pipe, no device."""
import json
import multiprocessing
import time
import threading

from .profile import check
from .voice import Disagreement


def worker(conn,root,stand,name):
    from .assets import Assets
    try:
        import vosk
        vosk.SetLogLevel(-1)
        path = Assets(root,stand=stand).get(name)
        model = vosk.Model(str(path))
        conn.send_bytes(b"ready")
        while True:
            pcm = conn.recv_bytes(12*32000)
            check(pcm and not len(pcm)%2,"audio_size")
            rec = vosk.KaldiRecognizer(model,16000)
            pieces = []
            for pos in range(0,len(pcm),3200):
                if rec.AcceptWaveform(pcm[pos:pos+3200]):
                    pieces.append(json.loads(rec.Result())["text"])
            pieces.append(json.loads(rec.FinalResult())["text"])
            result = " ".join(p for p in pieces if p).strip().encode()
            check(len(result)<=4096,"reply_size")
            conn.send_bytes(result)
    except (BrokenPipeError,EOFError):
        pass
    except Exception:
        try:
            conn.send_bytes(b"\xff")
        except OSError:
            pass
    finally:
        conn.close()


def enough_memory():
    import psutil
    return psutil.virtual_memory().available>=9.5*1024**3


class Decoder:
    def __init__(self,assets):
        self.assets = assets
        self.proc = self.pipe = None
        self.state = "off"
        self.lock = threading.RLock()
        self.closed = False

    def start(self,name="large"):
        with self.lock:
            if not self.closed:
                self._start(name)

    def _start(self,name):
        self.close()
        check(name in ("small","large"),"decoder")
        if name=="large":
            if not self.assets.pack.present():
                self.state = "missing"
                return
            if not enough_memory():
                self.state = "memory"
                return
        ctx = multiprocessing.get_context("spawn")
        child = None
        try:
            self.pipe,child = ctx.Pipe()
            self.proc = ctx.Process(target=worker,daemon=True,
                args=(child,self.assets.root,self.assets.pack.root.parent,name))
            self.proc.start()
            self.state = "loading"
            self.deadline = time.monotonic()+120
        except Exception:
            self.close("failed")
        finally:
            if child:
                child.close()

    def ready(self):
        with self.lock:
            return self._ready()

    def _ready(self):
        try:
            if self.state=="loading":
                if self.pipe.poll():
                    check(self.pipe.recv_bytes(16)==b"ready","load")
                    self.state = "ready"
                elif time.monotonic()>=self.deadline:
                    self.close("timeout")
            if self.state=="ready" and not self.proc.is_alive():
                self.close("failed")
        except (ValueError,OSError,EOFError):
            self.close("failed")
        return self.state=="ready"

    def compare(self,pcm,small,cancel,timeout=2.5):
        with self.lock:
            return self._compare(pcm,small,cancel,timeout)

    def _compare(self,pcm,small,cancel,timeout):
        if not pcm or len(pcm)>12*32000 or not small or not self.ready():
            return small
        try:
            limit = time.monotonic()+timeout
            self.pipe.send_bytes(pcm)
            while not self.pipe.poll(.025):
                if (cancel and cancel.is_set()) or time.monotonic()>=limit:
                    self.close("timeout")
                    return small
            alternate = self.pipe.recv_bytes(4096).decode("utf8")
            if alternate and alternate!=small:
                return Disagreement(small,alternate)
        except (ValueError,OSError,EOFError):
            self.close("failed")
        return small

    def shutdown(self):
        with self.lock:
            self.closed = True
            self.close()

    def close(self,state="off"):
        with self.lock:
            self._close(state)

    def _close(self,state):
        self.state = state
        if self.proc and self.proc.pid is not None:
            if self.proc.is_alive():
                self.proc.terminate()
            self.proc.join(2)
        if self.pipe:
            self.pipe.close()
        self.pipe = self.proc = None
