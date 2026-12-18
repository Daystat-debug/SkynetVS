"""Complete utterances only. No fallback and no imported model proposals."""
from dataclasses import dataclass
import re
from .kernel.language import parse
from .knowledge import APPS


@dataclass(frozen=True)
class ReminderQuery:
    phrase: str
    day: str = ""
    exact: bool = False


@dataclass(frozen=True)
class Intent:
    skill: str
    value: str | ReminderQuery = ""
    lookup: str = ""


QUESTIONS = frozenset({"ask_unit","ask_duration","ask_search","ask_provider","ask_target","ask_reminder","ask_window"})


LITERAL = {
    "привет":"GREET","статус таймера":"TIMER_STATUS","список напоминаний":"LIST_REMINDERS",
    "отмени напоминание":"CANCEL_REMINDER","громче":"VOLUME_UP","тише":"VOLUME_DOWN",
    "выключи звук":"MUTE","включи звук":"UNMUTE","включи музыку":"MUSIC_PLAY",
    "поставь музыку на паузу":"MUSIC_PAUSE","следующий трек":"MUSIC_NEXT",
    "предыдущий трек":"MUSIC_PREV","трек сначала":"MUSIC_RESTART",
    "закрой окно":"CLOSE_ACTIVE_WINDOW","активное окно":"ACTIVE_WINDOW_INFO",
    "включи диктовку":"DICTATION_MODE_ON","выключи диктовку":"DICTATION_MODE_OFF",
    "стоп слушать":"STOP_LISTEN","замолчи":"STOP_TALKING",
}


def interpret(text):
    if type(text) is not str or not text.isprintable() or not 1<=len(text)<=256:
        return Intent("DENY")
    s = " ".join(text.lower().replace("ё","е").split()).removesuffix(".")
    if s in LITERAL:
        return Intent(LITERAL[s])
    if match:=re.fullmatch("(открой|закрой) мое (?:приложение )?([а-я]{2,28})",s):
        return Intent("OPEN_APP" if match[1]=="открой" else "CLOSE_APP",match[2],"alias")
    if match:=re.fullmatch("(открой|закрой) (?:приложение )?([а-я]{2,28})",s):
        verb,name = match.groups()
        skill = "OPEN_APP" if verb=="открой" else "CLOSE_APP"
        if name in APPS:
            return Intent(skill,APPS[name])
        return Intent("DENY")
    if match:=re.fullmatch("(?:поставь|запусти) таймер режим ([а-я]{2,28})",s):
        return Intent("SET_TIMER",match[1],"duration")
    if match:=re.fullmatch("громкость (100|[1-9]?[0-9])",s):
        return Intent("SET_VOLUME",match[1])
    if match:=re.fullmatch("напомни через ([1-9][0-9]{0,3}) минут[уы]? ([а-я0-9 ]{1,80})",s):
        return Intent("CREATE_REMINDER",match[1]+" "+match[2])
    act = parse(s).act
    if act in ("set","ask_unit","ask_duration","cancel","withdraw"):
        return Intent("CANCEL_TIMER" if act=="cancel" else "SET_TIMER",s)
    return Intent("DENY")
