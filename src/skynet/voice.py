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


OPEN_SCREENSHOTS_DIR_PHRASES = frozenset({
    "открой папку снимков",
    "открой папку скриншотов",
    "покажи папку снимков",
    "покажи папку скриншотов",
    "покажи снимки",
    "покажи скриншоты",
    "открой снимки",
    "открой скриншоты",
})
OPEN_RECORDINGS_DIR_PHRASES = frozenset({
    "открой папку записей",
    "покажи папку записей",
    "открой мои записи",
    "покажи мои записи",
})
TIME_QUERY_PHRASES = frozenset({
    "который час",
    "сколько времени",
    "сколько сейчас времени",
    "подскажи время",
    "скажи время",
    "текущее время",
})
DATE_QUERY_PHRASES = frozenset({
    "какая сегодня дата",
    "какое сегодня число",
    "какой сегодня день",
    "сегодняшняя дата",
    "назови дату",
})
_RU_WEEKDAYS = (
    "понедельник",
    "вторник",
    "среда",
    "четверг",
    "пятница",
    "суббота",
    "воскресенье",
)
_RU_MONTHS_GEN = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


def normalize_open_folder_shortcut(text: str) -> str | None:
    if type(text) is not str:
        return None
    clean = _strip_politeness_and_address(text)
    if clean in OPEN_SCREENSHOTS_DIR_PHRASES:
        return "screenshots"
    if clean in OPEN_RECORDINGS_DIR_PHRASES:
        return "recordings"
    return None


def normalize_time_date_command(text: str) -> str | None:
    if type(text) is not str:
        return None
    clean = _strip_politeness_and_address(text)
    if clean in TIME_QUERY_PHRASES:
        return "time"
    if clean in DATE_QUERY_PHRASES:
        return "date"
    return None


def format_local_time_date(kind: str, *, now: float | None = None) -> str:
    from datetime import datetime
    dt = datetime.fromtimestamp(now) if now is not None else datetime.now()
    if kind == "time":
        return f"Сейчас {dt.hour:02d}:{dt.minute:02d}."
    if kind == "date":
        wd = _RU_WEEKDAYS[dt.weekday()]
        mon = _RU_MONTHS_GEN[dt.month - 1]
        return f"Сегодня {wd}, {dt.day} {mon} {dt.year} года."
    raise ValueError("clock_kind")


_CHAIN_MAX_STEPS = 5
_STRONG_CHAIN_SEP_RE = re.compile(
    r"(?:\s*;\s*|(?:,\s*|\s+)(?:(?:а|и)\s+(?:потом|затем|после\s+этого|после\s+чего|дальше|далее)|после\s+этого|после\s+чего|затем|потом|дальше|далее)(?:,\s*|\s+))",
    re.I,
)
_AND_CHAIN_SEP_RE = re.compile(r"(?:,\s*|\s+)и\s+", re.I)
_CHAIN_COMMAND_HEADS = frozenset({
    "открой", "запусти", "закрой", "включи", "включай", "выключи", "отключи",
    "покажи", "найди", "поищи", "ищи", "поиск", "погугли", "загугли",
    "напиши", "напечатай", "введи", "поставь", "установи", "выставь", "заведи",
    "сделай", "увеличь", "добавь", "прибавь", "подними", "уменьши", "убавь",
    "понизь", "снизь", "верни", "восстанови", "разблокируй", "заглуши", "убери",
    "переключи", "продолжи", "возобнови", "воспроизведи", "играй", "останови",
    "остановись", "приостанови", "тормозни", "пропусти", "скипни", "повтори",
    "начни", "начинай", "закончи", "заверши", "прекрати", "выйди", "перейди",
    "нажми", "вставь", "сотри", "удали", "стереть", "отмени", "сними",
    "напомни", "создай", "проверь", "проверить", "обнови", "обновись",
    "сохрани", "запиши", "записывай", "заблокируй", "очисти",
    "перезапусти", "перезапустись", "перезагрузи", "перезагрузись",
    "скажи", "расскажи", "подскажи", "назови", "определи",
    "привет", "здравствуй", "добрый", "алло", "ты",
    "громче", "тише", "громкость", "звук", "пауза", "музыку", "песню", "трек",
    "видео", "ролик", "следующий", "следующая", "следующее",
    "предыдущий", "предыдущая", "предыдущее", "прошлый", "прошлая", "прошлое",
    "назад", "с", "таймер", "статус", "состояние", "диагностика", "отчет",
    "список", "мои", "напоминания", "погода", "какая", "какое", "какой",
    "какие", "что", "сколько", "который", "текущее", "сегодняшняя", "есть",
    "мой", "ip", "айпи", "ай", "скрин", "скриншот", "снимок", "активное",
    "режим", "новая", "перенос", "ввод", "enter", "энтер", "таб", "tab",
    "стоп", "хватит", "замолчи", "ютуб", "youtube", "сейчас",
})


def _starts_with_command_head(text: str) -> bool:
    norm = " ".join(text.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    norm = re.sub(r"^пожалуйста[, ]+", "", norm)
    if not norm:
        return False
    first = norm.split(" ", 1)[0].strip(" .,!?;:—-«»\"'„“")
    return first in _CHAIN_COMMAND_HEADS


def is_ergonomic_shell_command(text: str) -> bool:
    return bool(
        normalize_voice_update_command(text)
        or normalize_open_folder_shortcut(text) is not None
        or normalize_time_date_command(text) is not None
    )


def _classify_chain_step(seg: str, *, now=None) -> tuple[bool, bool]:
    """Return (is_valid_step, is_free_text_argument_command)."""
    clean = seg.strip().rstrip(",;").strip()
    if not clean or len(clean) > 256 or not clean.isprintable():
        return (False, False)
    if is_ergonomic_shell_command(clean):
        return (True, False)
    from .language import parse
    intent = parse(clean, now)
    if intent.skill == "DENY":
        return (False, False)
    if intent.skill in ("APPEND_DRAFT", "SEARCH_WEB", "SEARCH_YOUTUBE", "CREATE_REMINDER"):
        return (True, True)
    if intent.skill in ("LIST_REMINDERS", "CANCEL_REMINDER") and bool(getattr(intent.value, "phrase", "")):
        return (True, True)
    return (True, False)


def split_ergonomic_command_chain(text: str, *, now=None, max_steps: int = _CHAIN_MAX_STEPS) -> list[str]:
    """Split a multi-command ergonomic Russian utterance into 2..5 validated standalone commands.

    Returns a single-element list [cleaned] for single commands, invalid splits, or chains exceeding max_steps.
    """
    if type(text) is not str or not text.isprintable():
        return []
    raw = " ".join(text.split()).strip()
    if not raw or len(raw) > 512:
        return []
    body = address(raw)
    if body == "":
        return [raw]
    cleaned = body.strip() if body is not None else raw
    if not cleaned:
        return []

    strong_spans: list[tuple[int, int, bool]] = [
        (m.start(), m.end(), True) for m in _STRONG_CHAIN_SEP_RE.finditer(cleaned)
    ]
    weak_spans: list[tuple[int, int, bool]] = []
    for m in _AND_CHAIN_SEP_RE.finditer(cleaned):
        ms, me = m.start(), m.end()
        if any(not (me <= ss or ms >= se) for ss, se, _ in strong_spans):
            continue
        weak_spans.append((ms, me, False))
    candidates = sorted(strong_spans + weak_spans, key=lambda item: item[0])
    if not candidates:
        return [cleaned]

    step_cache: dict[str, tuple[bool, bool]] = {}

    def classify(segment: str) -> tuple[bool, bool]:
        res = step_cache.get(segment)
        if res is None:
            res = _classify_chain_step(segment, now=now)
            step_cache[segment] = res
        return res

    memo: dict[tuple[int, int], list[str] | None] = {}
    hard_cap = max(max_steps + 2, 8)

    def solve(pos: int, depth: int) -> list[str] | None:
        key = (pos, depth)
        if key in memo:
            return memo[key]
        rem = cleaned[pos:].strip().rstrip(",;").strip()
        if not rem:
            memo[key] = None
            return None
        best: list[str] | None = None
        if depth < hard_cap:
            for sep_start, sep_end, is_strong in candidates:
                if sep_start <= pos:
                    continue
                left = cleaned[pos:sep_start].strip().rstrip(",;").strip()
                if not left:
                    continue
                right_raw = cleaned[sep_end:].strip()
                if not right_raw or not _starts_with_command_head(right_raw):
                    continue
                left_ok, left_free = classify(left)
                if not left_ok:
                    continue
                if not is_strong and left_free:
                    continue
                tail = solve(sep_end, depth + 1)
                if tail is not None:
                    cand = [left, *tail]
                    if best is None or len(cand) > len(best):
                        best = cand
        if best is not None:
            memo[key] = best
            return best
        rem_ok, _ = classify(rem)
        memo[key] = [rem] if rem_ok else None
        return memo[key]

    result = solve(0, 0)
    if result is not None and 2 <= len(result) <= max_steps:
        return result
    return [cleaned]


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
            span = 22 if getattr(self.host, "policy", "strict_lab") == "ergonomic" else 12
            expires = min(now+span,follow[1]) if active else now+span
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
            max_dur = 18.0 if getattr(self.host, "policy", "strict_lab") == "ergonomic" else 9.0
            if (not isinstance(result,Endpoint) or self.output or (self.host.pending and not decision) or self.awaiting
                    or self.host.epoch!=ticket[1] or self.host.platform.generation!=ticket[2]
                    or self.device!=ticket[3] or self.host.dictating()
                    or not 0<result.duration<=max_dur or result.finished<ticket[4]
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
            ergo_policy = getattr(self.host, "policy", "strict_lab") == "ergonomic"
            max_len = 384 if ergo_policy else 256
            if (self.host.epoch!=w.epoch or self.host.ready()>=w.expires or w.device!=self.device
                    or type(text) is not str or len(text)>max_len or not text.isprintable()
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
            if ergo_policy and not p and not self.host.dictating():
                chain_steps = split_ergonomic_command_chain(text, now=self.host.ready())
                if len(chain_steps) >= 2:
                    return dict(status="VOICE_COMMAND_CHAIN", steps=chain_steps, text=text)
                if len(text) > 256:
                    return None
                if normalize_voice_update_command(text):
                    return dict(status="VOICE_UPDATE_CHECK", text=text)
                folder_target = normalize_open_folder_shortcut(text)
                if folder_target is not None:
                    return dict(status="VOICE_SHELL_COMMAND", kind="folder", target=folder_target, text=text)
                clock_target = normalize_time_date_command(text)
                if clock_target is not None:
                    return dict(status="VOICE_SHELL_COMMAND", kind="clock", target=clock_target, text=text)
            elif len(text) > 256:
                return None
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
