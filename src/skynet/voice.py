"""Only an owner review can submit a voice event. No command authority during playback."""
import re
import time
from dataclasses import dataclass, replace
from io import BytesIO
import wave

from .intents import QUESTIONS
from .profile import token,check


@dataclass(frozen=True)
class Window:
    id: str
    epoch: int
    expires: int
    device: str


@dataclass(frozen=True)
class ExampleWindow(Window):
    context: str
    generation: int
    version: int


@dataclass(frozen=True)
class Disagreement:
    small: str
    large: str


@dataclass(frozen=True)
class Readings:
    first: str
    alternatives: tuple[str,...]


@dataclass(frozen=True)
class Endpoint:
    text: str | Disagreement | Readings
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


VOICE_APPROVE_PHRASES = frozenset({
    "да",
    "давай",
    "подтверждаю",
    "подтвердить",
    "принять",
    "выполняй",
    "выполни",
    "хорошо",
    "ладно",
    "закрой",
    "запускай",
})
VOICE_RECYCLE_APPROVE_PHRASES = frozenset({
    "подтверждаю очистку",
    "подтверждаю удаление",
    "очистить корзину",
    "очисти корзину",
})
VOICE_REJECT_PHRASES = frozenset({
    "нет",
    "отмена",
    "отменить",
    "не надо",
    "не нужно",
    "стоп",
    "отбой",
})
RECYCLE_VOICE_CONFIRM_HINT = "Для очистки корзины скажите «Подтверждаю очистку» или «Отмена»."

COMMAND_WINDOW_CLOSE_PHRASES = frozenset({
    "спасибо",
    "все",
    "достаточно",
    "хватит",
    "отбой",
    "все спасибо",
})
COMMAND_WINDOW_THANK_PHRASES = frozenset({
    "спасибо",
    "все спасибо",
})


def normalize_command_window_close(text: str) -> str | None:
    if type(text) is not str:
        return None
    body = address(text)
    raw = body if body is not None else text
    norm = " ".join(raw.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    if norm in COMMAND_WINDOW_THANK_PHRASES:
        return "thanks"
    if norm in COMMAND_WINDOW_CLOSE_PHRASES:
        return "close"
    return None


REMINDERS_SPEAK_TODAY_PHRASES = frozenset({
    "на сегодня",
    "сегодня",
    "сегодняшние",
    "только на сегодня",
    "только сегодня",
    "за сегодня",
    "today",
})
REMINDERS_SPEAK_ALL_PHRASES = frozenset({
    "все",
    "все напоминания",
    "озвучь все",
    "прочитай все",
    "читай все",
    "давай все",
    "all",
})
REMINDERS_SPEAK_NONE_PHRASES = frozenset({
    "не надо",
    "не нужно",
    "не озвучивать",
    "не озвучивай",
    "не читай",
    "отмена",
    "отменить",
    "нет",
    "ничего",
    "стоп",
    "отбой",
    "хватит",
    "спасибо",
    "none",
})


def normalize_reminders_speak_choice(text: str) -> str | None:
    if type(text) is not str:
        return None
    body = address(text)
    raw = body if body is not None else text
    norm = " ".join(raw.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    if norm in REMINDERS_SPEAK_TODAY_PHRASES:
        return "today"
    if norm in REMINDERS_SPEAK_ALL_PHRASES:
        return "all"
    if norm in REMINDERS_SPEAK_NONE_PHRASES:
        return "none"
    return None


VOICE_UPDATE_CHECK_PHRASES = frozenset({
    "проверь обновление",
    "проверь обновления",
    "проверить обновление",
    "проверить обновления",
    "есть ли обновление",
    "есть ли обновления",
    "обнови скайнет",
    "обнови помощник",
    "обнови программу",
    "обновись",
    "запусти обновление",
})
VOICE_UPDATE_APPROVE_PHRASES = frozenset({
    "да",
    "давай",
    "желаю",
    "обнови",
    "обновляй",
    "установи",
    "запускай",
    "запусти",
    "подтверждаю",
    "подтвердить",
    "хорошо",
})


def _strip_politeness_and_address(text: str) -> str:
    body = address(text)
    raw = body if body is not None else text
    norm = " ".join(raw.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    parts = [p.strip(" .,!?;:—-«»\"'„“") for p in norm.split()]
    parts = [p for p in parts if p and p != "пожалуйста"]
    return " ".join(parts)


def normalize_voice_update_command(text: str) -> bool:
    if type(text) is not str:
        return False
    return _strip_politeness_and_address(text) in VOICE_UPDATE_CHECK_PHRASES


def normalize_voice_update_decision(text: str) -> str | None:
    if type(text) is not str:
        return None
    clean = _strip_politeness_and_address(text)
    if clean in VOICE_REJECT_PHRASES or clean == "reject":
        return "reject"
    if clean in VOICE_UPDATE_APPROVE_PHRASES or clean == "approve":
        return "approve"
    return None


def normalize_voice_decision(text: str, *, skill: str = "") -> str | None:
    if type(text) is not str:
        return None
    body = address(text)
    raw = body if body is not None else text
    norm = " ".join(raw.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    if norm in VOICE_REJECT_PHRASES:
        return "reject"
    if str(skill or "") == "EMPTY_RECYCLE_BIN":
        if norm in VOICE_RECYCLE_APPROVE_PHRASES:
            return "approve"
        return None
    if norm in VOICE_APPROVE_PHRASES:
        return "approve"
    return None


def pcm(data):
    check(type(data) is bytes and 44<=len(data)<=400000,"wav_size")
    with wave.open(BytesIO(data),"rb") as wav:
        check(wav.getnchannels()==1 and wav.getframerate()==16000 and wav.getsampwidth()==2
              and wav.getcomptype()=="NONE" and 1600<=wav.getnframes()<=160000,"wav_format")
        samples = wav.readframes(wav.getnframes())
        check(len(samples)==2*wav.getnframes(),"truncated")
        return samples


def correction(first,options,addressed):
    """One editable reading. Never invent text or rank a winner across meanings."""
    from difflib import SequenceMatcher
    from .language import parse,normalize
    from .targets import ITEM
    from .search import protected

    if type(options) is not tuple or not 1<=len(options)<=8:
        return None
    blocked = r"\b(?:не|нет|ни|нельзя|без|и|или|либо|если|вместо|отмен\w*|пример|цитата|сказа\w*|потом|давай|но|только|хватит|стоп|передумал\w*)\b"
    def safe(s):
        return bool(re.fullmatch("[а-я -]{2,96}",s) and not re.search(blocked,s))
    raw = normalize(first)
    if not safe(raw) or parse(raw).skill!="DENY":
        return None
    found = {}
    for value in options:
        if type(value) is not str or len(value)>120 or not value.isprintable():
            return None
        prefix = address(value)
        if addressed!=(prefix is not None) or prefix=="":
            return None
        text = normalize(prefix or value)
        if not safe(text) or protected(text):
            return None
        intent = parse(text)
        if intent.skill!="DENY":
            found.setdefault(intent,text)
    if len(found)!=1:
        return None
    (intent,text), = found.items()
    music_skills = {"MUSIC_PLAY","MUSIC_PAUSE","MUSIC_NEXT","MUSIC_PREV","MUSIC_RESTART"}
    if intent.lookup or not (
            intent.skill in {"OPEN_APP","OPEN_FOLDER","OPEN_SETTINGS","OPEN_URL"} and intent.value in ITEM
            or intent.skill in music_skills and intent.value in ("","browser")
            or intent.skill in {"SHOW_IP","SYSTEM_STATUS","GREET","VOLUME_UP","VOLUME_DOWN","MUTE","UNMUTE"}):
        return None
    # Keep the first word and require close agreement on the entire phrase.
    if (raw.split()[0]!=text.split()[0] or len(raw.split())<2
            or SequenceMatcher(None,raw,text,autojunk=False).ratio()<.85):
        return None
    if intent.skill=="SHOW_IP":
        scope = r"\b(?:внешн|публичн|наружн|локальн|внутренн)"
        if re.findall(scope,raw)!=re.findall(scope,text):
            return None
    else:
        if intent.skill in music_skills:
            browser_cue = r"\b(?:видео\w*|ролик\w*|браузер\w*|ютуб\w*)"
            music_cue = r"\b(?:музык\w*|трек\w*|песн\w*|песен\w*|композиц\w*)"
            raw_browser = bool(re.search(browser_cue,raw))
            raw_music = bool(re.search(music_cue,raw))
            if intent.value=="browser" and (not raw_browser or raw_music):
                return None
            if intent.value=="" and raw_browser:
                return None
        if raw.split()[-1]!=text.split()[-1]:
            return None
    return text,intent.skill


class Voice:
    def __init__(self,host):
        self.host = host
        self.window = self.preview = self.edit = None
        self.output = None
        self.device = "lab"
        self.awaiting = None
        self.sample = None
        self.require_address = self.field_input = False
        self.listener = None

    def _detach(self):
        self.window = self.preview = self.output = self.listener = self.sample = self.edit = None
        self.awaiting = None

    def discard_preview(self, uid: str | None = None) -> bool:
        with self.host.lock:
            if self.preview is not None and (uid is None or self.preview[0] == uid):
                self.preview = None
                return True
            return False

    def _ergonomic_decision_pending(self, now=None) -> bool:
        if self.host.closed or getattr(self.host, "policy", "strict_lab") != "ergonomic":
            return False
        p = self.host.pending
        if not p or p[2] not in ("windows", "action", "replace"):
            return False
        return p[1] > (self.host.ready() if now is None else now)

    def _ergonomic_pending_skill(self) -> str:
        p = self.host.pending
        if not p or len(p) < 4:
            return ""
        kind, payload = p[2], p[3]
        if kind == "replace":
            return "SET_TIMER"
        if kind in ("windows", "action") and isinstance(payload, tuple) and len(payload) >= 2:
            return str(getattr(payload[1], "skill", "") or "")
        return ""

    def reset(self,device=None):
        with self.host.lock:
            self._detach()
            self.device = device or self.device
            self.host.cancel()

    def enter_text(self):
        """Revoke every audio ticket. Only Host can consume the original question."""
        with self.host.lock:
            self._detach()
            pending = self.host.pending
            if pending and pending[2] in QUESTIONS:
                # Bind even a late answer so it cannot become a fresh command.
                return pending[0]
            self.host.cancel()
            return ""

    def begin_sample(self,*,example=False):
        """The lesson microphone has no route to receive(), accept_local() or submit()."""
        with self.host.lock:
            check(not self.output and not self.host.dictating(),"sample_busy")
            if example:
                check(not self.host.pending and not self.host.blocked("START_LEARNING"),"example_busy")
            self.reset()
            fields = (token(),self.host.epoch,self.host.ready()+12,self.device)
            self.sample = (ExampleWindow(*fields,self.host.context,self.host.platform.generation,self.host.profile.version)
                           if example else Window(*fields))
            return self.sample.id

    def finish_sample(self,uid,text,*,example=False):
        with self.host.lock:
            w = self.sample
            if not w or w.id!=uid:
                return None
            self.sample = None
            if (self.host.closed or example!=isinstance(w,ExampleWindow) or self.host.dictating()
                    or self.output or w.epoch!=self.host.epoch or self.host.ready()>=w.expires or
                    w.device!=self.device or type(text) is not str or not text.isprintable()
                    or not 1<=len(text)<=120):
                return None
            if example:
                from .examples import Example
                from .knowledge import phrase_key
                if (w.context!=self.host.context or w.generation!=self.host.platform.generation
                        or w.version!=self.host.profile.version):
                    return None
                return self.host._voice_example(Example(uid,w.context,phrase_key(text)))
            return text.strip() or None

    def speaking(self,ack=False):
        with self.host.lock:
            pending = self.host.pending
            if (pending and pending[2] in QUESTIONS) or (ack and self.awaiting) or self._ergonomic_decision_pending():
                self.window = self.preview = self.edit = None
            else:
                self.reset()
            self.listener = self.sample = self.edit = None
            self.output = token()
            return self.output

    def finished(self,uid):
        with self.host.lock:
            if self.output==uid:
                self.output = None

    def open(self,wake=False):
        with self.host.lock:
            check(not self.output,"echo")
            self.listener = self.sample = self.edit = None
            now = self.host.ready()
            follow,self.awaiting = self.awaiting,None
            active = bool(wake and follow and follow[0]==self.host.epoch and follow[1]>now)
            p = self.host.pending
            answer = bool(p and p[2] in QUESTIONS and p[1]>now)
            decision = self._ergonomic_decision_pending(now)
            if answer or active or decision:
                self.window = self.preview = self.edit = None
            else:
                self.reset()
            self.binding = self.host.platform.generation
            self.field_input = self.host.dictating()
            self.require_address = wake and not (active or answer or self.host.dictating())
            expires = min(now+12,follow[1]) if active else now+12
            if answer or decision:
                expires = min(expires,p[1])
            self.window = Window(token(),self.host.epoch,expires,self.device)
            return self.window

    def arm(self):
        """Long idle time grants no command window. Consume this ticket at one endpoint."""
        with self.host.lock:
            self.host.ready()
            decision = self._ergonomic_decision_pending()
            check(not self.output and (not self.host.pending or decision) and not self.awaiting
                  and not self.host.dictating(),"standby_busy")
            if decision:
                self._detach()
            else:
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
            decision = self._ergonomic_decision_pending()
            if (not isinstance(result,Endpoint) or self.output or (self.host.pending and not decision) or self.awaiting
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
            readings = text if isinstance(text,Readings) else None
            if readings:
                text = readings.first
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
                if (self.binding!=self.host.platform.generation or self.host.pending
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
            from .language import interpret_request
            from .search import protected
            p = self.host.pending
            if self.binding!=self.host.platform.generation or self.field_input!=self.host.dictating():
                return None
            prefix = address(text)
            if self.require_address and prefix is None:
                return None
            if self._ergonomic_decision_pending():
                spoken = prefix if prefix else text
                pending_skill = self._ergonomic_pending_skill()
                dec_action = normalize_voice_decision(spoken, skill=pending_skill)
                if dec_action in ("approve", "reject"):
                    event = self.host.event(spoken, "", uid=w.id)
                    self.preview = (token(), w, event, None)
                    return dict(
                        text=spoken,
                        review=self.preview[0],
                        decision_voice=dec_action,
                        decision_skill=pending_skill,
                    )
                return dict(status="DECISION_IGNORED", text=spoken, decision_skill=pending_skill)
            if readings and (p or self.host.dictating() or prefix=="" or
                             interpret_request(prefix or text,self.host.ready()).skill!="DENY"):
                return None
            if prefix=="":
                if p:
                    return None
                self.awaiting = (w.epoch,self.host.ready()+15)
                return dict(status="WAKE")
            if prefix:
                text = prefix
            if (
                getattr(self.host, "policy", "strict_lab") == "ergonomic"
                and not p
                and not self.host.dictating()
                and normalize_voice_update_command(text)
            ):
                return dict(status="VOICE_UPDATE_CHECK", text=text)
            command = None
            if p and p[2] in QUESTIONS:
                reply = p[0]
            elif not self.host.dictating():
                command = interpret_request(text,self.host.ready())
            if command and command.skill=="DENY":
                if protected(text):
                    return None
                evidence = self.host.personal(text)
                if evidence.state!="unique":
                    if evidence.state=="missing":
                        if readings:
                            alternative = correction(text,readings.alternatives,prefix is not None)
                            if alternative:
                                phrase,skill = alternative
                                if self.host.blocked(skill):
                                    return None
                                self.edit = (token(),w,phrase,skill)
                                return dict(status="CORRECTION",text=text,suggestion=phrase,edit=self.edit[0])
                        suggestion = self.host.platform.language.draft(text)
                        if suggestion:
                            return dict(status="DRAFT",suggestion=suggestion,text=text)
                    return None
            focus = None
            if (command and command.skill=="ACTIVE_WINDOW_INFO"
                    and "ACTIVE_WINDOW_INFO" in self.host.platform.reads):
                focus = self.host.platform.preview_focus()
            elif (command and command.skill=="CLOSE_ACTIVE_WINDOW" and command.value=="foreground"
                  and command.skill in self.host.platform.skills):
                focus = self.host.platform.preview_close()
            event = self.host.event(text,reply,uid=w.id)
            if self.field_input:
                event = replace(event,expires=min(event.expires,w.expires))
            self.preview = (token(),w,event,focus)
            return dict(text=text,review=self.preview[0])

    def take_correction(self,uid):
        """One local edit. This path cannot submit an event or confirm a pending action."""
        with self.host.lock:
            item,self.edit = self.edit,None
            if not item or item[0]!=uid:
                return None
            _,w,text,skill = item
            if (self.host.closed or self.output or self.host.pending or self.host.dictating()
                    or self.host.epoch!=w.epoch or self.host.ready()>=w.expires
                    or self.device!=w.device or self.binding!=self.host.platform.generation
                    or self.host.blocked(skill)):
                return None
            return text

    def _review(self,uid):
        item = self.preview
        if not item or item[0]!=uid or self.output or self.host.closed:
            return None
        _,w,event,_ = item
        if (self.host.epoch!=w.epoch or self.binding!=self.host.platform.generation
                or self.field_input!=self.host.dictating()
                or self.device!=w.device or self.host.ready()>=w.expires):
            return None
        if event.reply:
            p = self.host.pending
            if not p or p[0]!=event.reply or p[2] not in QUESTIONS:
                return None
        return event

    def inspect_review(self,uid):
        """Show the actual event. A reply is never copied into the command composer."""
        with self.host.lock:
            event = self._review(uid)
            if not event:
                return None
            if not event.reply:
                return event.text,None
            question = self.host.answer_slot(event.reply)
            if question:
                return event.text,question

    def accept_field(self,uid,skill,value):
        """One local selection in the same dictation turn. No command fallback."""
        from .language import FIELD_ACTIONS,dictated
        with self.host.lock:
            # A late callback must not consume a newer transcript.
            if type(uid) is not str or not self.preview or self.preview[0]!=uid:
                return None
            event = self._review(uid)
            self.preview = None
            if (not event or not self.field_input or event.reply or self.host.pending
                    or dictated(event.text).skill not in FIELD_ACTIONS
                    or type(skill) is not str or skill not in FIELD_ACTIONS or type(value) is not str):
                return None
            if skill=="APPEND_DRAFT":
                if not value.isprintable() or not value.strip() or len(value)>256:
                    return None
                event = replace(event,text=value)
            elif value:
                return None
            return self.host.submit(event,field_action=skill)

    def accept_local(self,uid,*,answer=None):
        with self.host.lock:
            # A late callback must not consume a newer transcript.
            if type(uid) is not str or not self.preview or self.preview[0]!=uid:
                return None
            event = self._review(uid)
            focus = self.preview[3] if event else None
            self.preview = None
            if not event:
                return None
            if answer is not None:
                # The owner may change only the text of this same bounded reply.
                if (not event.reply or type(answer) is not str or not answer.isprintable()
                        or not answer.strip() or len(answer)>256):
                    return None
                event = replace(event,text=answer)
            return self.host.submit(event,focus=focus) if focus is not None else self.host.submit(event)
