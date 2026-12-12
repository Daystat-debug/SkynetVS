"""Local agreements. No free-text rule interpreter and no action port."""
from dataclasses import dataclass
import re

APPS = {"блокнот":"notepad", "калькулятор":"calc", "редактор":"editor","браузер":"browser"}
CONTEXTS = ("home","work")
RESERVED = set(APPS)|set("нет не да отмена потом сейчас или вместо если закрой открой".split())


# Only an owner can name a phrase. These values are data, never command text.
PHRASE_READS = {"GREET":"Приветствие","TIMER_STATUS":"Остаток времени на таймере"}


# Only parameter-free operations. No application, file, arbitrary text or capture authority.
PHRASE_ACTIONS = {
    "START_LEARNING":"Открыть раздел памяти",
    "VOLUME_UP":"Прибавить громкость на один шаг",
    "VOLUME_DOWN":"Убавить громкость на один шаг",
    "MUTE":"Выключить звук",
    "UNMUTE":"Включить звук",
    "AUDIO_OUTPUT_HEADPHONES":"Перейти на наушники",
    "AUDIO_OUTPUT_SPEAKERS":"Перейти на колонки",
    "AUDIO_OUTPUT_TOGGLE":"Переключить выход звука",
    "MUSIC_PLAY":"Продолжить воспроизведение",
    "MUSIC_PAUSE":"Поставить музыку на паузу",
    "MUSIC_NEXT":"Следующий трек",
    "MUSIC_PREV":"Предыдущий трек",
    "MUSIC_RESTART":"Начать трек сначала",
}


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


def action_name(name):
    # Also reserve mentions of capture and explicit parameters for the built-in routes.
    return not re.search(r"\b(?:захват\w*|видеозапис\w*|аудиозапис\w*|экран\w*|микрофон\w*|"
                         r"процент\w*|раза?|только|кроме|запрет\w*|нельзя|когда|чтобы|затем|либо)\b",name)


def phrase_label(value):
    return PHRASE_READS.get(value) or PHRASE_ACTIONS.get(value) or (
        f"Таймер на {value} с" if value.isdecimal() else "Неизвестная привязка")


@dataclass(frozen=True)
class Lesson:
    kind: str
    context: str
    name: str
    value: str

    def valid(self):
        if self.kind=="phrase":
            if (self.context not in CONTEXTS or type(self.name) is not str or type(self.value) is not str
                    or not phrase_allowed(self.name)):
                return False
            if self.value in PHRASE_ACTIONS:
                return action_name(self.name)
            return self.value in PHRASE_READS or bool(re.fullmatch("[1-9][0-9]{0,4}",self.value)
                                                     and int(self.value)<=86400)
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
