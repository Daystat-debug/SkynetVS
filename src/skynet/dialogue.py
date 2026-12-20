"""A question binds a single missing argument, never a confirmation or a new operation."""
from dataclasses import dataclass
import re

from . import targets,search
from .intents import Intent
from .temporal import quantity


PROMPTS = {
    "SCREENSHOT":"Что снять? Выбранное окно, основной экран или все экраны?",
    "OPEN_APP":"Какое приложение открыть?",
    "CLOSE_APP":"Какое приложение закрыть в выбранном окне?",
    "OPEN_FOLDER":"Какую папку открыть?",
    "OPEN_URL":"Какой сайт открыть?",
    "OPEN_SETTINGS":"Какой раздел настроек открыть?",
    "SET_VOLUME":"Какую громкость установить? Назовите число от нуля до ста.",
}


@dataclass(frozen=True)
class Argument:
    skill: str
    generation: int

    def fill(self,text):
        if self.skill in targets.DOMAIN:
            return targets.answer(self.skill,text)
        if self.skill in search.PROVIDERS:
            return search.answer(self.skill,text)
        if self.skill=="SCREENSHOT":
            from .snapshots import LABEL
            raw = " ".join(text.lower().replace("ё","е").split()).removesuffix(".")
            for mode,name in LABEL.items():
                if raw==name.lower():
                    return Intent(self.skill,mode)
            return None
        if self.skill=="SET_VOLUME":
            raw = " ".join(text.lower().replace("ё","е").split()).removesuffix(".")
            m = re.fullmatch(r"(?:на )?([0-9]{1,3}|[а-я ]+?)(?:%| процент(?:а|ов)?)?",raw)
            value = quantity(m[1]) if m else None
            if value is not None and 0<=value<=100:
                return Intent(self.skill,str(value))


@dataclass(frozen=True)
class ProviderChoice:
    generation: int
    query: str
    allowed: tuple[str,...]

    def fill(self,text):
        skill = search.destination(text)
        if skill in self.allowed:
            return Intent(skill,self.query)


@dataclass(frozen=True)
class ReminderChoice:
    """The displayed order is frozen. The answer cannot name an arbitrary ID or operation."""
    generation: int
    ids: tuple[str,...]
    days: tuple[str,...]
    skill: str = "CANCEL_REMINDER"

    def fill(self,text):
        raw = " ".join(text.lower().replace("ё","е").split()).removesuffix(".")
        words = {"первое":1,"второе":2,"третье":3,"номер один":1,"номер два":2,"номер три":3}
        index = words.get(raw.removeprefix("выбери "))
        if m:=re.fullmatch(r"(?:номер )?([123])",raw):
            index = int(m[1])
        if raw and self.days.count(raw)==1:
            index = self.days.index(raw)+1
        if index and index<=len(self.ids):
            return Intent(self.skill,"id:"+self.ids[index-1])


@dataclass(frozen=True)
class WindowChoice:
    """The displayed candidate window list is frozen. Selecting a slot still requires A2 approval."""
    generation: int
    code: str
    targets: tuple[tuple,...]
    titles: tuple[str,...]
    skill: str = "CLOSE_APP"

    def fill(self,text):
        if not isinstance(text,str) or not text.strip():
            return None
        raw = " ".join(text.lower().replace("ё","е").split()).rstrip(".?!")
        if not raw:
            return None
        limit = min(5,len(self.targets))
        if limit<=0:
            return None
        stripped = raw
        for _ in range(3):
            changed = False
            for pref in ("выбери ","закрой ","окно "):
                if stripped.startswith(pref):
                    stripped = stripped[len(pref):].strip()
                    changed = True
            if not changed:
                break
        if stripped.endswith(" окно") and stripped!="окно":
            stripped = stripped[:-5].strip()
        words = {
            "1":1,"2":2,"3":3,"4":4,"5":5,
            "номер 1":1,"номер 2":2,"номер 3":3,"номер 4":4,"номер 5":5,
            "номер один":1,"номер два":2,"номер три":3,"номер четыре":4,"номер пять":5,
            "один":1,"два":2,"три":3,"четыре":4,"пять":5,
            "первое":1,"первый":1,
            "второе":2,"второй":2,
            "третье":3,"третий":3,
            "четвертое":4,"четвертый":4,
            "пятое":5,"пятый":5,
        }
        index = words.get(stripped)
        if index is None:
            norm_titles = [" ".join(str(t).lower().replace("ё","е").split()).rstrip(".?!")
                           for t in self.titles[:limit]]
            for candidate in (raw,stripped):
                if candidate and norm_titles.count(candidate)==1:
                    index = norm_titles.index(candidate)+1
                    break
        if index and 1<=index<=limit:
            return Intent(self.skill,f"choice:{index-1}")
        return None


def reminder_choice(generation,items,now,expires):
    from datetime import date
    today = date.fromtimestamp(now)
    def relative(timestamp):
        offset = (date.fromtimestamp(timestamp)-today).days
        if date.fromtimestamp(expires)==today and 0<=offset<=2:
            return ("сегодня","завтра","послезавтра")[offset]
        return ""
    days = tuple(relative(r["deadline"]) for r in items)
    return ReminderChoice(generation,tuple(r["id"] for r in items),days)


def missing(intent,port):
    skill = intent.skill
    if intent.value or skill not in PROMPTS and skill not in search.PROVIDERS:
        return None
    if (skill=="OPEN_URL" or skill in search.PROVIDERS) and not port.options.get("network"):
        raise ValueError("network_disabled")
    if skill=="SCREENSHOT" and (not port.screens or (getattr(port,"ergonomic",False) and getattr(port,"target",None) is None)):
        return None
    if skill=="CLOSE_APP" and not port.last_open:
        port.window()
    slot = Argument(skill,port.generation)
    if skill in search.PROVIDERS:
        return "ask_search",slot,dict(provider=search.PROVIDERS[skill])
    return "ask_target",slot,dict(skill=skill,prompt=PROMPTS[skill])
