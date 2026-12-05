"""One cancellable decoder with no device, command dispatcher or profile access."""
import json
import multiprocessing
import time

from modules.desktop_vosk_store import selected, store


def worker(conn, rate):
    try:
        from vosk import Model, KaldiRecognizer, SetLogLevel
        SetLogLevel(-1)
        path = selected()
        model = Model(str(path))
        rec = KaldiRecognizer(model, rate)
        parts = []
        conn.send_bytes(b"+" + path.name.encode("ascii"))
        while True:
            frame = conn.recv_bytes(65536)
            flags, pcm = frame[0], frame[1:]
            if flags & 2:
                rec.Reset()
                parts.clear()
            endpoint = rec.AcceptWaveform(pcm)
            if endpoint:
                parts.append(json.loads(rec.Result())["text"])
            if flags & 1:
                parts.append(json.loads(rec.FinalResult())["text"])
                conn.send_bytes(" ".join(filter(None, parts)).encode("utf8"))
                parts.clear()
                rec.Reset()
            else:
                conn.send_bytes(b"")
    except (EOFError, BrokenPipeError):
        pass
    except Exception as error:
        try:
            conn.send_bytes(b"!" + type(error).__name__.encode("ascii"))
        except OSError:
            pass
    finally:
        conn.close()


class LargeDecoder:
    def __init__(self, closing, rate):
        self.closing = closing
        self.proc = None
        self.conn = None
        self.state = "absent"
        self.model_id = None
        self.using = False
        self.fresh = True
        self.deadline = 0
        try:
            if not (store() / "active.json").is_file():
                return
            import psutil
            # 8.27 GiB measured peak plus headroom for the running desktop.
            if psutil.virtual_memory().available < 9.5 * 1024**3:
                self.state = "small:low_memory"
                return
            ctx = multiprocessing.get_context("spawn")
            self.conn, child = ctx.Pipe()
            try:
                self.proc = ctx.Process(target=worker, args=(child, rate), daemon=True)
                self.proc.start()
            finally:
                child.close()
            self.state = "loading"
            self.deadline = time.monotonic() + 120
        except Exception as error:
            self.fail(type(error).__name__)

    def fail(self, reason):
        self.state = "failed:" + reason
        self.close()

    def close(self):
        if self.proc is not None and self.proc.pid is not None:
            if self.proc.is_alive():
                self.proc.terminate()
            self.proc.join(2)
        if self.conn is not None:
            self.conn.close()
        self.using = False

    def reset_segment(self):
        self.fresh = True

    def frame(self, pcm, final, small):
        """One consumer calls this. Small owns boundaries even if the worker dies mid-word."""
        if self.state.startswith("failed:") or self.state in {"absent", "small:low_memory"}:
            return small
        try:
            if self.state == "loading":
                if self.conn.poll():
                    msg = self.conn.recv_bytes(256)
                    if not msg.startswith(b"+"):
                        raise ValueError(msg.decode(errors="replace"))
                    self.model_id = msg[1:].decode("ascii")
                    self.state = "ready"
                elif time.monotonic() >= self.deadline:
                    raise TimeoutError("load")
            if self.fresh:
                self.using = self.state == "ready"
            result = small
            if self.using and not self.closing.is_set():
                self.conn.send_bytes(bytes([int(final) | (2 if self.fresh else 0)]) + pcm)
                end = time.monotonic() + 2.5
                while not self.conn.poll(.04):
                    if self.closing.is_set() or time.monotonic() >= end:
                        raise TimeoutError("decode")
                reply = self.conn.recv_bytes(16384).decode("utf8")
                if reply.startswith("!"):
                    raise ValueError(reply)
                if final and reply:
                    result = reply
            self.fresh = bool(final)
            return result
        except (ValueError, OSError, EOFError, TimeoutError) as error:
            self.fail(str(error)[:80] or type(error).__name__)
            return small
