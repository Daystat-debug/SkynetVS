"""Local agreements. No free-text rule interpreter and no action port."""
from dataclasses import dataclass
import re

APPS = {"блокнот":"notepad", "калькулятор":"calc", "редактор":"editor","браузер":"browser"}
CONTEXTS = ("home","work")
RESERVED = set(APPS)|set("нет не да отмена потом сейчас или вместо если закрой открой".split())


@dataclass(frozen=True)
class Lesson:
    kind: str
    context: str
    name: str
    value: str

    def valid(self):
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
