"""A question binds a single missing argument, never a confirmation or a new operation."""
from dataclasses import dataclass
import re

from . import targets,search
from .intents import Intent
from .temporal import quantity


PROMPTS = {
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
        if self.skill=="SET_VOLUME":
            raw = " ".join(text.lower().replace("ё","е").split()).removesuffix(".")
            m = re.fullmatch(r"(?:на )?([0-9]{1,3}|[а-я ]+?)(?:%| процент(?:а|ов)?)?",raw)
            value = quantity(m[1]) if m else None
            if value is not None and 0<=value<=100:
                return Intent(self.skill,str(value))


def missing(intent,port):
    skill = intent.skill
    if intent.value or skill not in PROMPTS and skill not in search.PROVIDERS:
        return None
    if (skill=="OPEN_URL" or skill in search.PROVIDERS) and not port.options.get("network"):
        raise ValueError("network_disabled")
    if skill=="CLOSE_APP" and not port.last_open:
        port.window()
    slot = Argument(skill,port.generation)
    if skill in search.PROVIDERS:
        return "ask_search",slot,dict(provider=search.PROVIDERS[skill])
    return "ask_target",slot,dict(skill=skill,prompt=PROMPTS[skill])
