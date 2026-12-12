"""Local agreements. No free-text rule interpreter and no action port."""
from dataclasses import dataclass
import re

APPS = {"блокнот":"notepad", "калькулятор":"calc", "редактор":"editor","браузер":"browser"}
CONTEXTS = ("home","work")
RESERVED = set(APPS)|set("нет не да отмена потом сейчас или вместо если закрой открой".split())


# Only an owner can name a phrase. These values are data, never command text.
PHRASE_READS = {"GREET":"Приветствие","TIMER_STATUS":"Остаток времени на таймере"}


def phrase_key(text):
    if type(text) is not str or len(text)>160 or not text.isprintable():
        return ""
    return " ".join(text.lower().replace("ё","е").split())


def phrase_allowed(name):
    if not (5<=len(name)<=120 and re.fullmatch(r"[а-я]+(?: [а-я]+){1,15}",name)):
        return False
    return not re.search(r"\b(?:да|нет|не|ни|никогда|отмен\w*|подтверж\w*|стоп|хватит|если|без|или|и|но|"
                         r"потом|вместо|цитата|пример|скажи|сказа\w*|говори\w*|скайнет|скай|откро\w*|"
                         r"закро\w*|запусти\w*|запис\w*|сним\w*|удал\w*|очист\w*|заблок\w*|"
                         r"выключ\w*|включ\w*|останов\w*|перезапусти\w*|напомн\w*|минут\w*|секунд\w*|час\w*)\b",name)


def phrase_label(value):
    return PHRASE_READS.get(value,f"Таймер на {value} с")


@dataclass(frozen=True)
class Lesson:
    kind: str
    context: str
    name: str
    value: str

    def valid(self):
        if self.kind=="phrase":
            return (self.context in CONTEXTS and type(self.name) is str and type(self.value) is str
                    and phrase_allowed(self.name)
                    and (self.value in PHRASE_READS or bool(re.fullmatch("[1-9][0-9]{0,4}",self.value)
                                                            and int(self.value)<=86400)))
        return (self.context in CONTEXTS and self.name not in RESERVED
                and re.fullmatch("[а-я]{2,28}",self.name) is not None
                and ((self.kind=="alias" and self.value in APPS.values()) or
                     (self.kind=="duration" and re.fullmatch("[1-9][0-9]{0,4}",self.value)
                      and int(self.value)<=86400)))


@dataclass(frozen=True)
class Evidence:
    state: str
    value: str = ""
    ids: tuple = ()


def infer(records,kind,context,name):
    candidates = [r for r in records if (r["kind"],r["context"],r["name"])==(kind,context,name)]
    if not candidates:
        return Evidence("missing")
    ids = tuple(sorted(r["id"] for r in candidates))
    values = {r["value"] for r in candidates}
    if len(candidates)>32:
        return Evidence("budget")
    if len(values)!=1:
        return Evidence("conflict",ids=ids)
    value = next(iter(values))
    if not Lesson(kind,context,name,value).valid():
        return Evidence("invalid")
    return Evidence("unique",value,ids)
