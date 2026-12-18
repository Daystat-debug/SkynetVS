"""Audio I/O independent of the action layer. No audio persistence for microphone input."""
import array
import base64
from collections import OrderedDict
import hashlib
import io
import ipaddress
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
from contextlib import closing,contextmanager
import subprocess
import tempfile
import threading
import time
import wave

from .profile import check
from .indication import Activity,Mic
from .mp3_acm import _AcmMp3Decoder,get_msacm32
from .voice import address,interruption,Endpoint
from .decoder import Decoder
from .winvoice import command,edge_text,ssml


_IPV4_RE = re.compile(
    r"(?<!\d)(?<!\d\.)"
    r"(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"(?!\d)(?!\.\d)"
)
_IPV6_TOKEN_RE = re.compile(r"[^\s,;()\[\]<>\"'«»]+")
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")
_CLOUD_IP_PLACEHOLDER = "IP-адрес показан на экране."
_EDGE_VOICE = "ru-RU-SvetlanaNeural"
_EDGE_CACHE_MAX_LEN = 180
_EDGE_RAM_MAX_ENTRIES = 64
_EDGE_RAM_MAX_BYTES = 8 * 1024 * 1024
_EDGE_DISK_MAX_FILES = 80
_EDGE_DISK_MAX_BYTES = 12 * 1024 * 1024
_EDGE_MAX_MP3_BYTES = 5_000_000
EDGE_PREWARM_PHRASES: tuple[str, ...] = (
    "Слушаю.",
    "Здравствуйте!",
    "Воспроизведение началось.",
    "Воспроизведение приостановлено.",
    "Трек сменился.",
    "Видео запущено.",
    "Видео поставлено на паузу.",
    "Сделала громче.",
    "Сделала тише.",
    "Громкость установлена.",
    "Звук выключен.",
    "Звук включён.",
    "Напоминание сохранено.",
    "Активного таймера нет.",
)


def _contains_ipv6(text: str) -> bool:
    if ":" not in text:
        return False
    for match in _IPV6_TOKEN_RE.finditer(text):
        tok = match.group(0)
        if tok.count(":") < 2:
            continue
        # Strip optional leading label prefix like "IPv6:fe80::1" when prefix is not pure hex.
        if "::" in tok or tok.count(":") >= 7:
            head, sep, tail = tok.partition(":")
            if sep and head and not all(c in _HEX_CHARS for c in head):
                tok = tail
        tok = tok.split("%", 1)[0].rstrip(".!?")
        if tok.endswith(":") and not tok.endswith("::"):
            tok = tok[:-1]
        if not tok or not any(c in _HEX_CHARS for c in tok):
            continue
        try:
            ipaddress.IPv6Address(tok)
            return True
        except ValueError:
            pass
    return False


_MEDIAPLAYER_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName presentationCore
Add-Type -AssemblyName WindowsBase
$payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
$uri = [Uri]::new([string]$payload.path)
$disp = [System.Windows.Threading.Dispatcher]::CurrentDispatcher
function Pump-Disp {
    $frame = New-Object System.Windows.Threading.DispatcherFrame
    $null = $disp.BeginInvoke(
        [System.Windows.Threading.DispatcherPriority]::Background,
        [System.Windows.Threading.DispatcherOperationCallback]{ param($arg) $arg.Continue = $false; $null },
        $frame
    )
    [System.Windows.Threading.Dispatcher]::PushFrame($frame)
}
$player = New-Object System.Windows.Media.MediaPlayer
$script:opened = $false
$script:ended = $false
$script:failed = $false
$player.add_MediaOpened({ $script:opened = $true })
$player.add_MediaEnded({ $script:ended = $true })
$player.add_MediaFailed({ $script:failed = $true })
try {
    $player.Volume = 1.0
    $player.Open($uri)
    $openDeadline = [DateTime]::UtcNow.AddSeconds(10)
    while (-not $script:opened -and -not $script:failed -and -not $player.NaturalDuration.HasTimeSpan -and [DateTime]::UtcNow -lt $openDeadline) {
        Pump-Disp
        Start-Sleep -Milliseconds 25
    }
    if ($script:failed) { exit 2 }
    $player.Play()
    $limit = [DateTime]::UtcNow.AddSeconds(60)
    while (-not $script:ended -and -not $script:failed -and [DateTime]::UtcNow -lt $limit) {
        Pump-Disp
        if ($player.NaturalDuration.HasTimeSpan) {
            $dur = $player.NaturalDuration.TimeSpan
            if ($dur.TotalMilliseconds -gt 0 -and $player.Position -ge $dur) {
                $script:ended = $true
                break
            }
        }
        Start-Sleep -Milliseconds 30
    }
    if ($script:failed -or -not $script:ended) { exit 2 }
    exit 0
} finally {
    try { $player.Stop() } catch {}
    try { $player.Close() } catch {}
}
"""


def _edge_volume(gain: int) -> str:
    """Softly map 0..100 speech gain to Edge TTS prosody volume (-100%, or -50%..+20%)."""
    g = max(0, min(100, int(gain)))
    if g == 0:
        return "-100%"
    if g <= 85:
        pct = round(-50 + (g - 1) * 50 / 84)
    else:
        pct = round((g - 85) * 20 / 15)
    return f"{pct:+d}%"


def _edge_pcm_scale(gain: int) -> float:
    """Local int16 PCM gain multiplier for streaming Svetlana (gain=85 -> 1.0x, 100 -> ~1.18x)."""
    g = max(0, min(100, int(gain)))
    return 0.0 if g <= 0 else min(1.35, g / 85.0)


def _scale_pcm16(pcm: bytes, scale: float) -> bytes:
    """Scale 16-bit signed little-endian PCM with saturation to [-32768, 32767]."""
    even_len = len(pcm) & ~1
    if even_len <= 0:
        return b""
    if abs(scale - 1.0) < 1e-6:
        return pcm[:even_len]
    if scale <= 0.0:
        return bytes(even_len)
    samples = array.array("h")
    samples.frombytes(pcm[:even_len])
    scaled = array.array(
        "h",
        (max(-32768, min(32767, int(round(s * scale)))) for s in samples),
    )
    return scaled.tobytes()


def _edge_cache_key(speed: int, cleaned_text: str) -> str:
    payload = f"edge|{_EDGE_VOICE}|{int(speed)}|{cleaned_text}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _is_edge_cacheable(sanitized_text: str, rendered_text: str, skill: str | None) -> bool:
    if skill == "SHOW_IP":
        return False
    if sanitized_text == _CLOUD_IP_PLACEHOLDER:
        return False
    if not rendered_text or not rendered_text.strip():
        return False
    if len(sanitized_text) > _EDGE_CACHE_MAX_LEN or len(rendered_text) > _EDGE_CACHE_MAX_LEN:
        return False
    return True


def _sounddevice_available() -> bool:
    try:
        import sounddevice as sd
        return getattr(sd, "RawOutputStream", None) is not None
    except Exception:
        return False


class _EdgeTtsCache:
    """Two-tier RAM + lazy atomic disk LRU cache for Edge TTS MP3 bytes."""

    def __init__(
        self,
        *,
        ram_max_entries: int = _EDGE_RAM_MAX_ENTRIES,
        ram_max_bytes: int = _EDGE_RAM_MAX_BYTES,
        disk_max_files: int = _EDGE_DISK_MAX_FILES,
        disk_max_bytes: int = _EDGE_DISK_MAX_BYTES,
    ):
        self._lock = threading.Lock()
        self._ram: OrderedDict[str, bytes] = OrderedDict()
        self._ram_bytes = 0
        self._ram_max_entries = max(1, int(ram_max_entries))
        self._ram_max_bytes = max(4096, int(ram_max_bytes))
        self._disk_max_files = max(1, int(disk_max_files))
        self._disk_max_bytes = max(4096, int(disk_max_bytes))

    def _ram_put_locked(self, key: str, data: bytes) -> None:
        old = self._ram.pop(key, None)
        if old is not None:
            self._ram_bytes -= len(old)
        if len(data) > self._ram_max_bytes:
            return
        self._ram[key] = data
        self._ram_bytes += len(data)
        while len(self._ram) > self._ram_max_entries or self._ram_bytes > self._ram_max_bytes:
            _, evicted = self._ram.popitem(last=False)
            self._ram_bytes -= len(evicted)

    def has(self, key: str, disk_dir: Path | None = None) -> bool:
        with self._lock:
            if key in self._ram:
                return True
        if disk_dir is not None:
            try:
                path = Path(disk_dir) / f"{key}.mp3"
                if path.is_file():
                    size = path.stat().st_size
                    return 0 < size <= _EDGE_MAX_MP3_BYTES
            except OSError:
                return False
        return False

    def get(self, key: str, disk_dir: Path | None = None) -> bytes | None:
        with self._lock:
            hit = self._ram.get(key)
            if hit is not None:
                self._ram.move_to_end(key)
                return hit
        if disk_dir is None:
            return None
        try:
            path = Path(disk_dir) / f"{key}.mp3"
            if not path.is_file():
                return None
            size = path.stat().st_size
            if not (0 < size <= _EDGE_MAX_MP3_BYTES):
                return None
            data = path.read_bytes()
            if not data:
                return None
            try:
                os.utime(path, None)
            except OSError:
                pass
        except OSError:
            return None
        with self._lock:
            self._ram_put_locked(key, data)
        return data

    def put(self, key: str, data: bytes, disk_dir: Path | None = None) -> None:
        if not data or len(data) > _EDGE_MAX_MP3_BYTES:
            return
        with self._lock:
            self._ram_put_locked(key, data)
        if disk_dir is None:
            return
        folder = Path(disk_dir)
        tmp: Path | None = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            final = folder / f"{key}.mp3"
            tmp = folder / f".{key}.{secrets.token_hex(4)}.tmp"
            with tmp.open("wb") as fh:
                fh.write(data)
                fh.flush()
            os.replace(tmp, final)
            tmp = None
            self._prune_disk(folder)
        except OSError:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def evict(self, key: str, disk_dir: Path | None = None) -> None:
        with self._lock:
            old = self._ram.pop(key, None)
            if old is not None:
                self._ram_bytes -= len(old)
        if disk_dir is not None:
            try:
                (Path(disk_dir) / f"{key}.mp3").unlink(missing_ok=True)
            except OSError:
                pass

    def _prune_disk(self, folder: Path) -> None:
        try:
            entries: list[tuple[float, int, Path]] = []
            total_bytes = 0
            for entry in folder.iterdir():
                if not entry.is_file() or entry.suffix != ".mp3":
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                entries.append((st.st_mtime, st.st_size, entry))
                total_bytes += st.st_size
            if len(entries) <= self._disk_max_files and total_bytes <= self._disk_max_bytes:
                return
            entries.sort(key=lambda item: item[0])
            count = len(entries)
            for _, size, path in entries:
                if count <= self._disk_max_files and total_bytes <= self._disk_max_bytes:
                    break
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    continue
                count -= 1
                total_bytes -= size
        except OSError:
            pass


def _play_mp3_mediaplayer(output: Path, cancel) -> bool:
    """Fallback MP3 playback via supervised WindowsPowerShell + WPF System.Windows.Media.MediaPlayer."""
    if cancel is not None and cancel.is_set():
        return False
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    exe = str(shell) if shell.is_file() else "powershell.exe"
    encoded = base64.b64encode(_MEDIAPLAYER_SCRIPT.encode("utf-16le")).decode("ascii")
    args = [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", encoded]
    payload = json.dumps({"path": str(output)}, ensure_ascii=False).encode("utf-8")
    with playback(cancel):
        child = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            if child.stdin is not None:
                try:
                    child.stdin.write(payload)
                except OSError:
                    pass
                finally:
                    try:
                        child.stdin.close()
                    except OSError:
                        pass
            deadline = time.monotonic() + 62.0
            while child.poll() is None:
                if cancel is not None and cancel.is_set():
                    child.kill()
                    child.wait()
                    return False
                if time.monotonic() >= deadline:
                    child.kill()
                    child.wait()
                    return False
                if cancel is not None:
                    cancel.wait(0.05)
                else:
                    time.sleep(0.05)
            if cancel is not None and cancel.is_set():
                return False
            check(child.returncode == 0, "mediaplayer_failed")
            return True
        finally:
            if child.poll() is None:
                try:
                    child.kill()
                except OSError:
                    pass
                try:
                    child.wait()
                except OSError:
                    pass


def sanitize_for_cloud_tts(text: str, skill: str | None = None) -> str:
    """Prevent IPv4/IPv6 addresses from ever being sent to cloud TTS providers."""
    if skill == "SHOW_IP":
        return _CLOUD_IP_PLACEHOLDER
    if not isinstance(text, str) or not text:
        return text
    if _IPV4_RE.search(text) or _contains_ipv6(text):
        return _CLOUD_IP_PLACEHOLDER
    return text


class AudioRun(threading.Event):
    """Cancellation belongs to one worker. A request is not a release receipt."""
    def __init__(self,kind,monitor=False):
        super().__init__()
        self.kind = kind
        self.activity = Activity()
        self.monitor = AudioRun("monitor") if monitor else None
        self.gate = threading.Lock()
        self.released = threading.Event()
        self.requested = self.clean = False
        # The owner may forbid the next input independently of the stream receipt.
        self.retire_input = False
        self.fault = None
        self.level = 0.0
        self.db_fs = -60.0
        self.speech_level = 0.0
        self.speech_db_fs = -60.0

    def set_level(self,level,db_fs):
        if self.is_set() or self.released.is_set():
            self.level,self.db_fs = 0.0,-60.0
            return
        self.level,self.db_fs = float(level),float(db_fs)

    def set_speech_level(self,level,db_fs):
        if self.is_set() or self.released.is_set():
            self.speech_level,self.speech_db_fs = 0.0,-60.0
            return
        self.speech_level,self.speech_db_fs = float(level),float(db_fs)

    def available(self):
        return not self.is_set() and not self.released.is_set()

    def set(self):
        with self.gate:
            self.level,self.db_fs = 0.0,-60.0
            self.speech_level,self.speech_db_fs = 0.0,-60.0
            if self.monitor:
                self.monitor.set()
            super().set()

    def request(self,claim):
        with self.gate:
            if self.available() and claim():
                self.level,self.db_fs = 0.0,-60.0
                self.speech_level,self.speech_db_fs = 0.0,-60.0
                self.requested = True
                super().set()

    def finish(self,cancelled):
        with self.gate:
            self.level,self.db_fs = 0.0,-60.0
            self.speech_level,self.speech_db_fs = 0.0,-60.0
            if self.monitor:
                self.monitor.level,self.monitor.db_fs = 0.0,-60.0
                self.monitor.speech_level,self.monitor.speech_db_fs = 0.0,-60.0
            self.clean = self.requested and cancelled
            self.released.set()

    def verify(self):
        return self.released.wait(5) and self.clean


def _synthesize(args,payload,timeout,cancel,cwd=None):
    """Own and reap one direct child. Never search for or stop a process by name."""
    if cancel is not None and cancel.is_set():
        return None
    with subprocess.Popen(args,cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW) as child:
        finished = threading.Event()
        def supervise():
            while not finished.wait(.025):
                if cancel.is_set():
                    if child.poll() is None:
                        child.kill()
                    return
        watcher = None
        try:
            if cancel is not None:
                watcher = threading.Thread(target=supervise,daemon=True)
                watcher.start()
            output,_ = child.communicate(payload,timeout=timeout)
        except BaseException:
            if child.poll() is None:
                child.kill()
            child.communicate()
            raise
        finally:
            finished.set()
            if watcher and watcher.ident is not None:
                watcher.join()
        if cancel is not None and cancel.is_set():
            return None
        check(child.returncode==0,"synthesis_failed")
        return output


def pcm_level(block: bytes) -> tuple[float, float]:
    """Pure 16-bit little-endian PCM RMS level (0.0..1.0, dBFS in -60.0..0.0). No audio devices."""
    if not block or len(block) < 2:
        return (0.0, -60.0)
    even_len = len(block) & ~1
    if even_len < 2:
        return (0.0, -60.0)
    samples = memoryview(block)[:even_len].cast("h")
    n = len(samples)
    if n == 0:
        return (0.0, -60.0)
    sq_sum = sum(x * x for x in samples)
    if sq_sum <= 0:
        return (0.0, -60.0)
    rms = math.sqrt(sq_sum / n) / 32768.0
    if rms <= 1e-3:
        return (0.0, -60.0)
    db_fs = min(0.0, max(-60.0, 20.0 * math.log10(rms)))
    if db_fs <= -60.0:
        return (0.0, -60.0)
    norm = min(1.0, max(0.0, (db_fs + 60.0) / 57.0))
    return (norm, db_fs)


def waveform(data):
    """Validate the exact PCM contract before opening an output device."""
    import array
    check(44<len(data)<=16777216 and data.startswith(b"RIFF"),"synthesis")
    with wave.open(io.BytesIO(data),"rb") as wav:
        n,rate = wav.getnframes(),wav.getframerate()
        check(wav.getsampwidth()==2 and wav.getnchannels()==1 and wav.getcomptype()=="NONE"
              and 8000<=rate<=48000 and 0<n<=rate*180,"pcm")
        frames = wav.readframes(n)
        check(len(frames)==n*2,"truncated_speech")
        peak = max(map(abs,array.array("h",frames)))
        check(peak>0,"silent_speech")
        return dict(frames=n,rate=rate,peak=peak)


def input_devices():
    import sounddevice as sd
    systems = sd.query_hostapis()
    return [(i,d["name"]+" · "+systems[d["hostapi"]]["name"]) for i,d in enumerate(sd.query_devices())
            if d["max_input_channels"]>0]


def resolve(name):
    if not name:
        import sounddevice as sd
        return sd.query_devices(kind="input")["index"]
    ids = [index for index,title in input_devices() if title==name]
    check(len(ids)==1,"missing_or_ambiguous_device")
    return ids[0]


def input_binding(name):
    """Pin PortAudio and the Windows multimedia default, including default-device aliases."""
    import comtypes
    from pycaw.pycaw import AudioUtilities
    comtypes.CoInitialize()
    try:
        index = resolve(name)
        return index,AudioUtilities.GetMicrophone().GetId()
    finally:
        comtypes.CoUninitialize()


class CaptureLimit:
    """One bounded turn. Activity can buy time, never an interpretation."""
    def __init__(self,seconds,extend=False):
        from collections import deque
        check(seconds is None or 0<seconds<=9,"duration")
        self.seconds = seconds or float("inf")
        self.remaining = int(seconds*32000) if seconds else float("inf")
        self.activity = deque(maxlen=20) if extend and self.seconds<9 else None

    def take(self,data,elapsed):
        if not self.remaining or elapsed>=self.seconds:
            self.remaining = 0
            return b""
        if self.activity is not None:
            # At least two 50 ms blocks above about -46 dBFS in the last second.
            samples = memoryview(data).cast("h")
            self.activity.append(sum(x*x for x in samples)>=len(samples)*160**2)
            if (self.remaining<=len(data) or elapsed>=self.seconds-.1) and sum(self.activity)>=2:
                self.remaining += int((9-self.seconds)*32000)
                self.seconds = 9
                self.activity = None
        piece = data if self.remaining>=len(data) else data[:self.remaining]
        self.remaining -= len(piece)
        return piece


@contextmanager
def device_stream(stream,*,cancel=None):
    # sounddevice's context manager ignores errors from Pa_CloseStream.
    # Closing discards remaining input. Output must drain or abort explicitly.
    activity = getattr(cancel,"activity",None)
    started = False
    try:
        # Opening the input can block while the owner revokes listening.
        check(cancel is None or not cancel.is_set(),"cancelled")
        stream.start()
        started = True
        if activity:
            activity.mic = {"address":Mic.ADDRESS,"monitor":Mic.INTERRUPT}.get(cancel.kind,Mic.COMMAND)
        yield stream
    finally:
        if cancel is not None:
            setter = getattr(cancel,"set_level",None)
            if setter:
                setter(0.0,-60.0)
            else:
                cancel.level,cancel.db_fs = 0.0,-60.0
        if activity:
            activity.mic = Mic.CLOSING
        try:
            stream.close(ignore_errors=False)
        except BaseException:
            if activity:
                activity.mic = Mic.UNKNOWN
            raise
        if activity:
            activity.mic = Mic.OFF if started or cancel.is_set() else Mic.ERROR


@contextmanager
def playback(cancel):
    activity = getattr(cancel,"activity",None)
    if activity:
        activity.playing = True
    try:
        yield
    finally:
        if cancel is not None:
            setter = getattr(cancel,"set_speech_level",None)
            if setter:
                setter(0.0,-60.0)
        if activity:
            activity.playing = False


def blocks(seconds,cancel,device=None,*,extend=False):
    import sounddevice as sd
    limit = CaptureLimit(seconds,extend)
    chunks = queue.Queue(maxsize=20)
    overflow = threading.Event()
    finished = threading.Event()
    def feed(data,frames,timing,status):
        if cancel.is_set():
            raise sd.CallbackStop()
        if chunks.full() or status or frames!=800 or len(data)!=1600:
            overflow.set()
            raise sd.CallbackAbort()
        at = time.monotonic()
        piece = limit.take(bytes(data),at-started)
        if piece:
            chunks.put_nowait((at,piece))
        if not limit.remaining:
            finished.set()
            raise sd.CallbackStop()
    check(not cancel.is_set(),"cancelled")
    size = 0
    activity = getattr(cancel,"activity",None)
    if activity:
        activity.mic = Mic.OPENING
    try:
        source = sd.RawInputStream(device=device,samplerate=16000,channels=1,dtype="int16",
                                   blocksize=800,callback=feed)
    except Exception:
        if activity:
            activity.mic = Mic.ERROR
        raise
    started = last = time.monotonic()
    with device_stream(source,cancel=cancel):
        try:
            while not finished.is_set() or not chunks.empty():
                check(not cancel.is_set(),"cancelled")
                try:
                    at,block = chunks.get(timeout=0.05)
                except queue.Empty:
                    check(not overflow.is_set() and time.monotonic()-last<1,"input_stalled")
                    if time.monotonic()-started>=limit.seconds:
                        break
                    continue
                last = time.monotonic()
                check(not cancel.is_set() and last-at<0.7,"stale_audio")
                check(not overflow.is_set(),"input_overrun")
                size += len(block)
                if cancel is not None:
                    lvl,db = pcm_level(block)
                    setter = getattr(cancel,"set_level",None)
                    if setter:
                        setter(lvl,db)
                    else:
                        cancel.level,cancel.db_fs = lvl,db
                yield block
        finally:
            check(not overflow.is_set(),"input_overrun")
    check(size>=3200,"no_input")


def close_input(chunks,cancel):
    # The optional secondary decoder may take seconds. Never wait with the input open.
    close = getattr(chunks,"close",None)
    if close:
        close()
    check(cancel is None or not cancel.is_set(),"cancelled")


def capture(seconds,cancel,device=None):
    return b"".join(blocks(seconds,cancel,device))


class Speech:
    def __init__(self,assets):
        self.assets = assets
        self.model = self.name = None
        self.secondary = Decoder(assets)
        self._edge_cache = _EdgeTtsCache()
        self._prewarm_lock = threading.Lock()
        self._prewarm_stop: threading.Event | None = None
        self._prewarm_thread: threading.Thread | None = None
        self._prewarm_target: tuple[int, str | None] | None = None

    def load(self,name):
        import vosk
        check(name in ("small","large"),"unknown_model")
        if self.model is None:
            vosk.SetLogLevel(-1)
            self.model = vosk.Model(str(self.assets.get("small")))
        if name!=self.name:
            if name=="large":
                self.secondary.start()
            else:
                self.secondary.close()
            self.name = name

    def status(self):
        if self.model is None:
            return "не загружена"
        return {"off":"малая","memory":"малая · для большой нужно 9,5 ГиБ",
                "missing":"малая · пакет не найден","loading":"малая · загрузка большой",
                "ready":"малая и большая","failed":"малая · ошибка декодера",
                "timeout":"малая · превышено время ожидания"}[self.secondary.state]

    def transcribe(self,frames):
        import vosk
        rec = vosk.KaldiRecognizer(self.model,16000)
        pieces = []
        for start in range(0,len(frames),3200):
            if rec.AcceptWaveform(frames[start:start+3200]):
                pieces.append(json.loads(rec.Result())["text"])
        pieces.append(json.loads(rec.FinalResult())["text"])
        return " ".join(v for v in pieces if v).strip()

    def readings(self,data,text,cancel,deadline):
        """One completed utterance only. Failure leaves the original text untouched."""
        import vosk
        from .voice import Readings
        from .language import interpret_request
        body = address(text)
        if (not data or len(data)>12*32000 or body=="" or len(text)>120 or
                interpret_request(body or text).skill!="DENY"):
            return text
        try:
            rec = vosk.KaldiRecognizer(self.model,16000)
            rec.SetMaxAlternatives(8)
            for i in range(0,len(data),1600):
                if time.monotonic()>=deadline or cancel and cancel.is_set():
                    break
                if rec.AcceptWaveform(bytes(data[i:i+1600])):
                    if i+1600<len(data):
                        return text
                    rows = json.loads(rec.Result())["alternatives"]
                    items = tuple(dict.fromkeys(r["text"].strip() for r in rows if r.get("text")))
                    if items and time.monotonic()<deadline and not (cancel and cancel.is_set()):
                        return Readings(text,items)
        except (RuntimeError,ValueError,TypeError,KeyError,AttributeError):
            pass
        return text

    def utterance(self,chunks,cancel=None,*,choices=False):
        """End on a Vosk endpoint. No partial hypothesis can request an action."""
        import vosk
        rec = vosk.KaldiRecognizer(self.model,16000)
        buffer = bytearray()
        for block in chunks:
            check(cancel is None or not cancel.is_set(),"cancelled")
            if (self.name=="large" or choices) and len(buffer)<=12*32000:
                buffer.extend(block)
            if rec.AcceptWaveform(block):
                text = json.loads(rec.Result())["text"].strip()
                if text:
                    close_input(chunks,cancel)
                    if choices and self.name=="small":
                        return self.readings(buffer,text,cancel,time.monotonic()+1)
                    return self.secondary.compare(buffer,text,cancel)
                buffer.clear()
        # A time limit is not a speech boundary. A prefix can be a valid but different command.
        return ""

    def addressed(self,chunks,cancel,validate=lambda:True,*,stop_only=False,choices=False):
        """Keep Vosk running over silent intervals and unaddressed utterances.
        Only an endpoint with word timing can enter the short review channel.
        """
        import vosk
        rec = vosk.KaldiRecognizer(self.model,16000)
        rec.SetWords(True)
        from collections import deque
        recent = deque(maxlen=240)
        last = time.monotonic()
        for block in chunks:
            check(not cancel.is_set(),"cancelled")
            if time.monotonic()-last>=1:
                check(validate(),"changed")
                last = time.monotonic()
            if not stop_only and (self.name=="large" or choices):
                recent.append(block)
            if rec.AcceptWaveform(block):
                result = json.loads(rec.Result())
                text = result.get("text","").strip()
                words = result.get("result")
                if not words or not text or address(text) is None:
                    recent.clear()
                    continue
                if stop_only and not interruption(text):
                    continue
                duration = words[-1]["end"]-words[0]["start"]
                if 0<duration<=9 and len(text)<=256:
                    check(validate() and not cancel.is_set(),"changed")
                    end = time.monotonic()
                    close_input(chunks,cancel)
                    if recent and self.name=="small":
                        text = self.readings(b"".join(recent),text,cancel,end+.70)
                    elif recent:
                        text = self.secondary.compare(b"".join(recent),text,cancel,timeout=.70)
                    return Endpoint(text,end,duration)
                recent.clear()
        # No FinalResult on a broken stream, stopped microphone or partial tail.
        return None

    def wait_address(self,options,cancel):
        self.load(options["model"])
        binding = input_binding(options["device"])
        device = binding[0]
        def valid():
            return input_binding(options["device"])==binding
        with closing(blocks(None,cancel,device)) as stream:
            endpoint = self.addressed(stream,cancel,valid,choices=True)
        check(not cancel.is_set(),"cancelled")
        check(endpoint is not None and valid(),"changed")
        return endpoint

    def hear(self,options,cancel,*,choices=False):
        self.load(options["model"])
        check(not cancel.is_set(),"cancelled")
        binding = input_binding(options["device"])
        extend = options.get("finish_phrase") is True
        with closing(blocks(options["seconds"],cancel,binding[0],extend=extend)) as stream:
            text = self.utterance(stream,cancel,choices=choices)
        check(not cancel.is_set(),"cancelled")
        check(binding==input_binding(options["device"]),"changed")
        return text

    def speak(self,text,options,cancel):
        if cancel.is_set():
            return False
        if not options.get("interrupt"):
            return self.play(text,options,cancel)
        # This reader holds neither Host nor the voice proposal channel.
        # It can only cancel this playback. The microphone closes before normal listening resumes.
        finished = threading.Event()
        errors = []
        reader_stop = getattr(cancel,"monitor",None)
        class Stop:
            kind = "monitor"
            activity = getattr(cancel,"activity",None)
            level = 0.0
            db_fs = -60.0

            @staticmethod
            def set_level(lvl,db):
                if Stop.is_set():
                    lvl,db = 0.0,-60.0
                Stop.level,Stop.db_fs = float(lvl),float(db)
                if reader_stop is not None:
                    reader_stop.set_level(lvl,db)

            @staticmethod
            def is_set():
                return finished.is_set() or cancel.is_set() or bool(reader_stop and reader_stop.is_set())
        def monitor():
            stopped = False
            try:
                if Stop.is_set():
                    stopped = bool(reader_stop and reader_stop.requested)
                    return
                binding = input_binding(options["device"])
                with closing(blocks(None,Stop,binding[0])) as stream:
                    signal = self.addressed(stream,Stop,lambda:binding==input_binding(options["device"]),
                                            stop_only=True)
                check(not Stop.is_set(),"cancelled")
                check(signal and interruption(signal.text),"monitor_ended")
                if not finished.is_set():
                    cancel.set()
            except Exception as exc:
                stopped = Stop.is_set() and isinstance(exc,ValueError) and str(exc)=="cancelled"
                if not stopped:
                    errors.append("monitor")
                    if reader_stop:
                        reason = str(exc) if isinstance(exc,ValueError) else ""
                        reader_stop.fault = reason if reason in (
                            "input_stalled","input_overrun","stale_audio","changed") else "monitor"
                    cancel.set()
            finally:
                if reader_stop:
                    reader_stop.finish(stopped)
        check(self.name==options["model"],"model_not_loaded")
        reader = threading.Thread(target=monitor,daemon=True)
        reader.start()
        try:
            ok = self.play(text,options,cancel)
        finally:
            if reader_stop:
                reader_stop.set()
            finished.set()
            reader.join()
        check(not errors,"monitor_unavailable")
        return ok

    def render(self,text,voice,speed=100,*,cancel=None):
        check(1<=len(text)<=400 and 70<=speed<=150,"speech_size")
        if cancel is not None and cancel.is_set():
            return None
        if voice=="ruslan":
            folder = self.assets.get("piper")
            with tempfile.TemporaryDirectory() as work:
                path = Path(work)/"reply.wav"
                args = [folder/"piper.exe","-q","-m",folder/"ruslan.onnx","--espeak_data",
                        folder/"espeak-ng-data","--length_scale",str(100/speed),"-f",path]
                if _synthesize(args,(text+"\n").encode(),12,cancel,folder) is None:
                    return None
                data = path.read_bytes()
        else:
            token = {"irina":"MSTTS_V110_ruRU_IrinaM","pavel":"MSTTS_V110_ruRU_PavelM"}[voice]
            payload = dict(token=token,speed=speed,ssml=ssml(text))
            data = _synthesize(command(),json.dumps(payload).encode(),14,cancel)
            if data is None:
                return None
        waveform(data)
        return data

    def _cache_dir_for(self,options) -> Path | None:
        if not options.get("edge_direct"):
            return None
        raw = options.get("tts_cache_dir")
        if not raw:
            return None
        return Path(raw)

    def stop_edge_prewarm(self) -> None:
        with self._prewarm_lock:
            stop_evt = self._prewarm_stop
            self._prewarm_stop = None
            self._prewarm_target = None
            if stop_evt is not None:
                stop_evt.set()

    def start_edge_prewarm(
        self,
        *,
        speed: int,
        cache_dir: Path | None,
        phrases: tuple[str, ...] = EDGE_PREWARM_PHRASES,
        pause: float = 0.35,
        initial_delay: float = 0.8,
    ) -> None:
        speed_i = max(70, min(150, int(speed)))
        target = (speed_i, str(cache_dir) if cache_dir is not None else None)
        with self._prewarm_lock:
            if (
                self._prewarm_target == target
                and self._prewarm_thread is not None
                and self._prewarm_thread.is_alive()
                and self._prewarm_stop is not None
                and not self._prewarm_stop.is_set()
            ):
                return
            if self._prewarm_stop is not None:
                self._prewarm_stop.set()
            stop_evt = threading.Event()
            self._prewarm_stop = stop_evt
            self._prewarm_target = target

            def _worker():
                if initial_delay > 0 and stop_evt.wait(initial_delay):
                    return
                try:
                    import asyncio
                    import edge_tts
                except Exception:
                    return
                comm_cls = getattr(edge_tts, "Communicate", None)
                if not callable(getattr(comm_cls, "stream", None)):
                    return
                if get_msacm32() is None:
                    return
                consecutive_failures = 0
                for raw_phrase in phrases:
                    if stop_evt.is_set():
                        return
                    sanitized = sanitize_for_cloud_tts(raw_phrase, None)
                    rendered = edge_text(sanitized)
                    if not _is_edge_cacheable(sanitized, rendered, None):
                        continue
                    key = _edge_cache_key(speed_i, rendered)
                    if self._edge_cache.has(key, disk_dir=cache_dir):
                        continue
                    try:
                        mp3 = self._fetch_edge_mp3(edge_tts, asyncio, rendered, speed_i, stop_evt, timeout_s=8.0)
                    except Exception:
                        consecutive_failures += 1
                        if consecutive_failures >= 2 or stop_evt.is_set():
                            return
                        continue
                    if stop_evt.is_set():
                        return
                    if mp3:
                        consecutive_failures = 0
                        self._edge_cache.put(key, mp3, disk_dir=cache_dir)
                    if pause > 0 and stop_evt.wait(pause):
                        return

            thread = threading.Thread(target=_worker, name="skynet-edge-prewarm", daemon=True)
            self._prewarm_thread = thread
            thread.start()

    @staticmethod
    def _fetch_edge_mp3(edge_tts, asyncio_mod, rendered_text: str, speed: int, stop_evt, *, timeout_s: float = 10.0) -> bytes:
        async def _pull() -> bytes:
            tts = edge_tts.Communicate(
                rendered_text,
                voice=_EDGE_VOICE,
                rate=f"{speed - 100:+d}%",
                volume="+0%",
            )
            buf = bytearray()
            async def _collect() -> bytes:
                async for msg in tts.stream():
                    if stop_evt.is_set():
                        return b""
                    if isinstance(msg, dict) and msg.get("type") == "audio":
                        chunk = msg.get("data")
                        if chunk:
                            buf.extend(chunk)
                            check(len(buf) <= _EDGE_MAX_MP3_BYTES, "speech_file")
                return bytes(buf)

            task = asyncio_mod.create_task(_collect())
            try:
                async with asyncio_mod.timeout(timeout_s):
                    while not task.done():
                        if stop_evt.is_set():
                            return b""
                        await asyncio_mod.wait((task,), timeout=0.05)
                    return task.result()
            finally:
                if not task.done():
                    task.cancel()
                await asyncio_mod.gather(task, return_exceptions=True)

        return asyncio_mod.run(_pull())

    @staticmethod
    def _play_mp3_file_legacy(output: Path, cancel) -> bool:
        import ctypes
        if cancel.is_set():
            return False
        use_fallback = False
        ole32 = getattr(ctypes.windll,"ole32",None)
        com_inited = False
        if ole32 is not None:
            try:
                com_inited = int(ole32.CoInitializeEx(None,2)) in (0,1)
            except Exception:
                com_inited = False
        try:
            send = ctypes.windll.winmm.mciSendStringW
            name = "voice"+secrets.token_hex(5)
            if send(f'open "{output}" type mpegvideo alias {name}',None,0,None)!=0:
                use_fallback = True
            else:
                opened = True
                try:
                    if cancel.is_set():
                        return False
                    if send("play "+name,None,0,None)!=0:
                        use_fallback = True
                    else:
                        with playback(cancel):
                            end = time.monotonic()+60
                            while not cancel.wait(0.1) and time.monotonic()<end:
                                state = ctypes.create_unicode_buffer(50)
                                check(send(f"status {name} mode",state,len(state),None)==0,"playback")
                                if state.value=="stopped":
                                    return True
                            return False
                finally:
                    if opened:
                        rc_close = send("close "+name,None,0,None)
                        if not use_fallback:
                            check(rc_close==0,"playback_close")
        finally:
            if com_inited and ole32 is not None:
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass
        if use_fallback:
            return _play_mp3_mediaplayer(output,cancel)
        return False

    def _play_mp3_buffer_fallback(self, mp3_bytes: bytes, cancel) -> bool:
        if cancel.is_set():
            return False
        check(0 < len(mp3_bytes) <= _EDGE_MAX_MP3_BYTES, "speech_file")
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "reply.mp3"
            output.write_bytes(mp3_bytes)
            check('"' not in str(output), "speech_file")
            return self._play_mp3_file_legacy(output, cancel)

    def _online_legacy(self, edge_tts, rendered_text: str, options, cancel) -> bool:
        import asyncio
        with tempfile.TemporaryDirectory() as work:
            output = Path(work)/"reply.mp3"
            vol = _edge_volume(options["gain"])
            async def generate():
                if cancel.is_set():
                    return
                tts = edge_tts.Communicate(rendered_text,voice=_EDGE_VOICE,
                    rate=f"{options['speed']-100:+d}%",volume=vol)
                task = asyncio.create_task(tts.save(str(output)))
                try:
                    async with asyncio.timeout(12):
                        while not task.done():
                            if cancel.is_set():
                                return
                            await asyncio.wait((task,),timeout=.05)
                        task.result()
                finally:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
            for attempt in range(2):
                if cancel.is_set():
                    return False
                try:
                    output.unlink(missing_ok=True)
                    asyncio.run(generate())
                    if cancel.is_set():
                        return False
                    check(0<output.stat().st_size<=_EDGE_MAX_MP3_BYTES and '"' not in str(output),"speech_file")
                    break
                except Exception:
                    if cancel.is_set() or attempt==1:
                        raise
            if cancel.is_set():
                return False
            return self._play_mp3_file_legacy(output,cancel)

    def _play_cached_mp3_acm(self, mp3_bytes: bytes, gain: int, cancel) -> bool:
        import sounddevice as sd
        if cancel.is_set():
            return False
        scale = _edge_pcm_scale(gain)
        with _AcmMp3Decoder() as dec:
            pcm = bytearray()
            pcm.extend(dec.feed(mp3_bytes))
            pcm.extend(dec.flush())
            rate = dec.sample_rate
        check(rate is not None and 8000 <= rate <= 48000 and len(pcm) >= 2, "pcm_decode")
        if cancel.is_set():
            return False
        chunk_bytes = max(2, (int(rate * 0.03) * 2) & ~1)
        setter = getattr(cancel, "set_speech_level", None)
        with device_stream(sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16")) as out, playback(cancel):
            pos = 0
            total = len(pcm) & ~1
            while pos < total and not cancel.is_set():
                piece = bytes(pcm[pos:pos + chunk_bytes])
                pos += chunk_bytes
                scaled = _scale_pcm16(piece, scale)
                if cancel.is_set():
                    break
                if setter:
                    setter(*pcm_level(scaled))
                out.write(scaled)
            if cancel.is_set():
                out.abort(ignore_errors=False)
                return False
            out.stop(ignore_errors=False)
        return True

    def _online_stream_attempt(
        self,
        edge_tts,
        rendered_text: str,
        speed: int,
        gain: int,
        cancel,
        *,
        cacheable: bool,
        cache_key: str,
        disk_dir: Path | None,
    ) -> tuple[bool, bool, BaseException | None]:
        """Run one streaming attempt. Returns (played_ok, allow_retry, error)."""
        import asyncio
        import sounddevice as sd

        if cancel.is_set():
            return (False, False, None)

        pcm_queue: queue.Queue = queue.Queue()
        mp3_accum = bytearray()
        stop_producer = threading.Event()
        stream_done = threading.Event()
        stream_completed = [False]
        acm_broken_flag = [False]
        loop_lock = threading.Lock()
        loop_ref: list = [None, None]

        def _abort_producer() -> None:
            stop_producer.set()
            with loop_lock:
                loop, task = loop_ref[0], loop_ref[1]
            if loop is not None and task is not None:
                try:
                    loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    pass

        async def _async_pull() -> None:
            loop = asyncio.get_running_loop()
            task = asyncio.current_task()
            with loop_lock:
                loop_ref[0] = loop
                loop_ref[1] = task
                already_stopped = stop_producer.is_set() or cancel.is_set()
            if already_stopped:
                return
            tts = edge_tts.Communicate(
                rendered_text,
                voice=_EDGE_VOICE,
                rate=f"{speed - 100:+d}%",
                volume="+0%",
            )
            dec = _AcmMp3Decoder()
            acm_broken = False
            try:
                async with asyncio.timeout(20):
                    async for msg in tts.stream():
                        if stop_producer.is_set() or cancel.is_set():
                            return
                        if not isinstance(msg, dict) or msg.get("type") != "audio":
                            continue
                        data = msg.get("data")
                        if not data:
                            continue
                        mp3_accum.extend(data)
                        check(len(mp3_accum) <= _EDGE_MAX_MP3_BYTES, "speech_file")
                        if not acm_broken:
                            try:
                                pcm = dec.feed(data)
                            except Exception as exc:
                                acm_broken = True
                                acm_broken_flag[0] = True
                                dec.close()
                                pcm_queue.put(("acm_error", exc, None))
                                continue
                            if pcm:
                                pcm_queue.put(("pcm", dec.sample_rate, pcm))
                if stop_producer.is_set() or cancel.is_set():
                    return
                check(len(mp3_accum) > 0, "no_audio")
                if not acm_broken:
                    try:
                        tail = dec.flush()
                    except Exception as exc:
                        acm_broken = True
                        acm_broken_flag[0] = True
                        pcm_queue.put(("acm_error", exc, None))
                    else:
                        if tail:
                            pcm_queue.put(("pcm", dec.sample_rate, tail))
                stream_completed[0] = True
                pcm_queue.put(("eof", dec.sample_rate, None))
            except asyncio.CancelledError:
                return
            except Exception as exc:
                if not (stop_producer.is_set() or cancel.is_set()):
                    pcm_queue.put(("error", exc, None))
            finally:
                dec.close()
                with loop_lock:
                    loop_ref[0] = None
                    loop_ref[1] = None
                stream_done.set()

        def _producer_main() -> None:
            try:
                asyncio.run(_async_pull())
            except Exception as exc:
                if not (stop_producer.is_set() or cancel.is_set()):
                    pcm_queue.put(("error", exc, None))
                stream_done.set()

        producer = threading.Thread(target=_producer_main, name="skynet-edge-stream", daemon=True)
        producer.start()

        prebuf = bytearray()
        rate: int | None = None
        eof = False
        fallback_needed = False
        scale = _edge_pcm_scale(gain)
        setter = getattr(cancel, "set_speech_level", None)

        try:
            # Phase 1: accumulate ~96 ms PCM prebuffer (or full short phrase) before opening device.
            while not eof:
                if cancel.is_set():
                    _abort_producer()
                    producer.join(timeout=1.0)
                    return (False, False, None)
                try:
                    kind, meta, payload = pcm_queue.get(timeout=0.015)
                except queue.Empty:
                    if stream_done.is_set():
                        eof = True
                        break
                    continue
                if kind == "pcm":
                    if rate is None and meta is not None:
                        rate = int(meta)
                        check(8000 <= rate <= 48000, "pcm")
                    prebuf.extend(payload)
                    if rate is not None:
                        prebuf_target = max(2, (int(rate * 0.096) * 2) & ~1)
                        if len(prebuf) >= prebuf_target:
                            break
                elif kind == "eof":
                    if rate is None and meta is not None:
                        rate = int(meta)
                    eof = True
                    break
                elif kind == "acm_error":
                    fallback_needed = True
                    break
                elif kind == "error":
                    _abort_producer()
                    producer.join(timeout=1.0)
                    return (False, True, meta)

            if fallback_needed:
                deadline = time.monotonic() + 15.0
                while not stream_done.wait(0.02):
                    if cancel.is_set() or time.monotonic() >= deadline:
                        _abort_producer()
                        break
                producer.join(timeout=1.0)
                if cancel.is_set():
                    return (False, False, None)
                if not mp3_accum:
                    return (False, True, ValueError("no_audio"))
                ok_fb = self._play_mp3_buffer_fallback(bytes(mp3_accum), cancel)
                if ok_fb and stream_completed[0] and cacheable and not cancel.is_set():
                    self._edge_cache.put(cache_key, bytes(mp3_accum), disk_dir=disk_dir)
                return (ok_fb, False, None)

            if cancel.is_set():
                _abort_producer()
                producer.join(timeout=1.0)
                return (False, False, None)

            if rate is None or len(prebuf) < 2:
                _abort_producer()
                producer.join(timeout=1.0)
                return (False, True, ValueError("no_audio"))

            chunk_bytes = max(2, (int(rate * 0.030) * 2) & ~1)
            try:
                raw_stream = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16")
            except Exception:
                # Could not open RawOutputStream: finish downloading MP3 and fall back to MCI/MediaPlayer.
                deadline = time.monotonic() + 15.0
                while not stream_done.wait(0.02):
                    if cancel.is_set() or time.monotonic() >= deadline:
                        _abort_producer()
                        break
                producer.join(timeout=1.0)
                if cancel.is_set():
                    return (False, False, None)
                ok_fb = self._play_mp3_buffer_fallback(bytes(mp3_accum), cancel)
                if ok_fb and stream_completed[0] and cacheable and not cancel.is_set():
                    self._edge_cache.put(cache_key, bytes(mp3_accum), disk_dir=disk_dir)
                return (ok_fb, False, None)

            # Phase 2: stream ~30 ms PCM chunks concurrently while producer downloads remaining MP3.
            stream_fault: BaseException | None = None
            with device_stream(raw_stream) as out, playback(cancel):
                while True:
                    while len(prebuf) >= chunk_bytes or (eof and len(prebuf) >= 2):
                        if cancel.is_set():
                            break
                        take = chunk_bytes if len(prebuf) >= chunk_bytes else (len(prebuf) & ~1)
                        piece = bytes(prebuf[:take])
                        del prebuf[:take]
                        scaled = _scale_pcm16(piece, scale)
                        if cancel.is_set():
                            break
                        if setter:
                            setter(*pcm_level(scaled))
                        out.write(scaled)
                    if cancel.is_set():
                        _abort_producer()
                        out.abort(ignore_errors=False)
                        producer.join(timeout=1.0)
                        return (False, False, None)
                    if eof:
                        break
                    try:
                        kind, meta, payload = pcm_queue.get(timeout=0.015)
                    except queue.Empty:
                        if stream_done.is_set():
                            eof = True
                        continue
                    if kind == "pcm":
                        prebuf.extend(payload)
                    elif kind == "eof":
                        eof = True
                    elif kind in ("error", "acm_error"):
                        stream_fault = meta
                        eof = True
                if stream_fault is not None:
                    out.abort(ignore_errors=False)
                    _abort_producer()
                    producer.join(timeout=1.0)
                    return (False, False, stream_fault)
                out.stop(ignore_errors=False)

            producer.join(timeout=1.0)
            if stream_completed[0] and cacheable and not cancel.is_set() and not acm_broken_flag[0] and mp3_accum:
                self._edge_cache.put(cache_key, bytes(mp3_accum), disk_dir=disk_dir)
            return (True, False, None)
        except BaseException:
            _abort_producer()
            producer.join(timeout=1.0)
            raise

    def online(self,text,options,cancel):
        if cancel.is_set():
            return False
        import edge_tts
        skill = options.get("speech_skill")
        sanitized = sanitize_for_cloud_tts(text, skill)
        check(
            options.get("online_once")
            and (options.get("network") or options.get("edge_direct"))
            and len(sanitized)<=400,
            "online_consent",
        )
        rendered_text = edge_text(sanitized)
        comm_cls = getattr(edge_tts, "Communicate", None)
        has_stream_api = callable(getattr(comm_cls, "stream", None))
        use_streaming = bool(has_stream_api and get_msacm32() is not None and _sounddevice_available())
        if not use_streaming:
            return self._online_legacy(edge_tts, rendered_text, options, cancel)

        speed = int(options["speed"])
        gain = int(options["gain"])
        disk_dir = self._cache_dir_for(options)
        cacheable = _is_edge_cacheable(sanitized, rendered_text, skill)
        cache_key = _edge_cache_key(speed, rendered_text) if cacheable else ""

        if cacheable:
            cached_mp3 = self._edge_cache.get(cache_key, disk_dir=disk_dir)
            if cached_mp3 is not None:
                try:
                    return self._play_cached_mp3_acm(cached_mp3, gain, cancel)
                except ValueError as exc:
                    if str(exc) in ("invalid_mp3_header", "pcm_decode"):
                        self._edge_cache.evict(cache_key, disk_dir=disk_dir)
                    else:
                        raise
                except Exception:
                    if cancel.is_set():
                        return False
                    return self._play_mp3_buffer_fallback(cached_mp3, cancel)

        for attempt in range(2):
            if cancel.is_set():
                return False
            played, allow_retry, err = self._online_stream_attempt(
                edge_tts,
                rendered_text,
                speed,
                gain,
                cancel,
                cacheable=cacheable,
                cache_key=cache_key,
                disk_dir=disk_dir,
            )
            if err is None:
                return played
            if cancel.is_set():
                return False
            if not allow_retry or attempt == 1:
                raise err
        return False

    def play(self,text,options,cancel):
        if cancel.is_set():
            return False
        if options["voice"]=="edge":
            if options.get("online_once") and (options.get("network") or options.get("edge_direct")):
                try:
                    return self.online(text,options,cancel)
                except Exception as exc:
                    if str(exc)=="playback_close":
                        raise
                    if cancel.is_set():
                        return False
            options = dict(options,voice="ruslan")
        import sounddevice as sd
        data = self.render(text,options["voice"],options["speed"],cancel=cancel)
        if cancel.is_set() or data is None:
            return False
        setter = getattr(cancel,"set_speech_level",None)
        with wave.open(io.BytesIO(data),"rb") as wav:
            check(wav.getsampwidth()==2 and wav.getnchannels()==1,"pcm")
            rate = wav.getframerate()
            if cancel.is_set():
                return False
            with device_stream(sd.RawOutputStream(samplerate=rate,channels=1,dtype="int16")) as out, playback(cancel):
                while not cancel.is_set() and (raw:=wav.readframes(rate//20)):
                    samples = array.array("h",raw)
                    chunk = array.array("h",(int(s*options["gain"]/100) for s in samples))
                    if cancel.is_set():
                        break
                    if setter:
                        setter(*pcm_level(chunk.tobytes()))
                    out.write(chunk)
                if cancel.is_set():
                    out.abort(ignore_errors=False)
                    return False
                out.stop(ignore_errors=False)
        return True
