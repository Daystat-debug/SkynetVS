"""Only an owner review can submit a voice event. No command authority during playback."""
import re
import time
from dataclasses import dataclass
from io import BytesIO
import wave

from .profile import token,check
from .intents import interpret


@dataclass(frozen=True)
class Window:
    id: str
    epoch: int
    expires: int
    device: str


@dataclass(frozen=True)
class Disagreement:
    small: str
    large: str


@dataclass(frozen=True)
class Endpoint:
    text: str | Disagreement
    finished: float
    duration: float


def address(text):
    """Return None for a missing prefix, empty text for a standalone address."""
    m = re.fullmatch(r"(?:скай ?н[еэ]т|skynet)(?:[ ,.!?:;—-]+(.*))?",text.strip(),re.I)
    return (m[1] or "").strip() if m else None


def interruption(text):
    command = address(text)
    return command is not None and command.lower() in {"замолчи","перестань говорить","прекрати говорить",
                                                        "хватит говорить"}


def pcm(data):
    check(type(data) is bytes and 44<=len(data)<=400000,"wav_size")
    with wave.open(BytesIO(data),"rb") as wav:
        check(wav.getnchannels()==1 and wav.getframerate()==16000 and wav.getsampwidth()==2
              and wav.getcomptype()=="NONE" and 1600<=wav.getnframes()<=160000,"wav_format")
        samples = wav.readframes(wav.getnframes())
        check(len(samples)==2*wav.getnframes(),"truncated")
        return samples


class Voice:
    def __init__(self,host):
        self.host = host
        self.window = self.preview = None
        self.output = None
        self.device = "lab"
        self.awaiting = None
        self.sample = None
        self.require_address = False
        self.listener = None

    def reset(self,device=None):
        with self.host.lock:
            self.window = self.preview = self.output = self.listener = self.sample = None
            self.device = device or self.device
            self.awaiting = None
            self.host.cancel()

    def begin_sample(self):
        """The lesson microphone has no route to receive(), accept_local() or submit()."""
        with self.host.lock:
            check(self.host.platform and not self.output and not self.host.dictating(),"sample_busy")
            self.reset()
            self.sample = Window(token(),self.host.epoch,self.host.ready()+12,self.device)
            return self.sample.id

    def finish_sample(self,uid,text):
        with self.host.lock:
            w = self.sample
            if not w or w.id!=uid:
                return None
            self.sample = None
            if (self.output or w.epoch!=self.host.epoch or self.host.ready()>=w.expires or
                    w.device!=self.device or type(text) is not str or not text.isprintable()
                    or not 1<=len(text)<=120):
                return None
            return text.strip() or None

    def speaking(self,ack=False):
        with self.host.lock:
            pending = self.host.pending
            if self.host.platform and ((pending and pending[2] in ("ask_unit","ask_duration"))
                                       or (ack and self.awaiting)):
                self.window = self.preview = None
            else:
                self.reset()
            self.listener = self.sample = None
            self.output = token()
            return self.output

    def finished(self,uid):
        with self.host.lock:
            if self.output==uid:
                self.output = None

    def open(self,wake=False):
        with self.host.lock:
            check(not self.output,"echo")
            self.listener = self.sample = None
            now = self.host.ready()
            follow,self.awaiting = self.awaiting,None
            active = bool(wake and follow and follow[0]==self.host.epoch and follow[1]>now)
            p = self.host.pending
            answer = bool(self.host.platform and p and p[2] in ("ask_unit","ask_duration") and p[1]>now)
            if answer or active:
                self.window = self.preview = None
            else:
                self.reset()
            self.binding = self.host.platform.generation if self.host.platform else None
            self.require_address = wake and not (active or answer or self.host.platform and self.host.dictating())
            expires = min(now+12,follow[1]) if active else now+12
            self.window = Window(token(),self.host.epoch,expires,self.device)
            return self.window

    def arm(self):
        """Long idle time grants no command window. Consume this ticket at one endpoint."""
        with self.host.lock:
            self.host.ready()
            check(self.host.platform and not self.output and not self.host.pending and not self.awaiting
                  and not self.host.dictating(),"standby_busy")
            self.reset()
            uid = token()
            self.listener = (uid,self.host.epoch,self.host.platform.generation,self.device,time.monotonic())
            return uid

    def endpoint(self,uid,result):
        with self.host.lock:
            ticket = self.listener
            if ticket is None or uid!=ticket[0]:
                return None
            self.listener = None
            if (not isinstance(result,Endpoint) or self.output or self.host.pending or self.awaiting
                    or self.host.epoch!=ticket[1] or self.host.platform.generation!=ticket[2]
                    or self.device!=ticket[3] or self.host.dictating()
                    or not 0<result.duration<=9 or result.finished<ticket[4]
                    or not 0<=time.monotonic()-result.finished<1):
                return None
            window = self.open(wake=True)
            return self.receive(window.id,result.text,final=True)

    def receive(self,uid,text,*,final,variants=()):
        with self.host.lock:
            w = self.window
            if not w or w.id!=uid or self.output or final is not True:
                return None
            self.window = None
            pair = text if isinstance(text,Disagreement) else None
            if pair:
                text = pair.small
            if (self.host.epoch!=w.epoch or self.host.ready()>=w.expires or w.device!=self.device
                    or type(text) is not str or len(text)>256 or not text.isprintable()
                    or len(variants)>5 or any(v!=text for v in variants)
                    or not text.strip()):
                return None
            if pair:
                # A disagreement can only fill an editable draft after a local click.
                if (not self.host.platform or self.binding!=self.host.platform.generation or self.host.pending
                        or self.host.dictating() or type(pair.large) is not str or not pair.large.isprintable()
                        or not 1<=len(pair.large)<=256 or pair.large==text):
                    return None
                first,second = address(text),address(pair.large)
                if self.require_address and (not first or not second):
                    return None
                if (first is None)!=(second is None) or first=="" or second=="":
                    return None
                return dict(status="DISAGREEMENT",text=first or text,suggestion=second or pair.large)
            reply = ""
            if self.host.platform:
                from .language import parse
                p = self.host.pending
                if self.binding!=self.host.platform.generation:
                    return None
                prefix = address(text)
                if self.require_address and prefix is None:
                    return None
                if prefix=="":
                    if p:
                        return None
                    self.awaiting = (w.epoch,self.host.ready()+15)
                    return dict(status="WAKE")
                if prefix:
                    text = prefix
                if p and p[2] in ("ask_unit","ask_duration"):
                    reply = p[0]
                elif not self.host.dictating() and parse(text,self.host.ready()).skill=="DENY":
                    evidence = self.host.personal(text)
                    if evidence.state!="unique":
                        if evidence.state=="missing":
                            suggestion = self.host.platform.language.draft(text)
                            if suggestion:
                                return dict(status="DRAFT",suggestion=suggestion,text=text)
                        return None
            elif interpret(text).skill=="DENY" or self.host.world.snapshot()[2]["dictation"]:
                return None
            self.preview = (token(),w,self.host.event(text,reply,uid=w.id))
            return dict(text=text,review=self.preview[0])

    def accept_local(self,uid):
        with self.host.lock:
            pending,self.preview = self.preview,None
            if not pending or pending[0]!=uid:
                return None
            _,w,event = pending
            if self.output or self.host.ready()>=w.expires or self.host.epoch!=w.epoch:
                return None
            if self.host.platform and self.binding!=self.host.platform.generation:
                return None
            return self.host.submit(event)
