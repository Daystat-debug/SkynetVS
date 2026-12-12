"""Independent acceptance of complete commands. Model scores can suggest, never grant."""
import json
from pathlib import Path
import re

from .intents import Intent,interpret
from .temporal import temporal,quantity
from .recording import request as capture_request

ENTITIES = json.loads(Path(__file__).with_name("entities.json").read_bytes())
ITEM = {e["code"]:e for section in ENTITIES.values() for e in section}
FORMS = {
    "GREET":"здравствуй|добрый день|ты тут|алло",
    "TIMER_STATUS":"сколько осталось на таймере|сколько осталось до конца таймера|проверь таймер",
    "LIST_REMINDERS":"какие у меня напоминания|покажи мои напоминания",
    "CANCEL_REMINDER":"отмени напоминание",
    "STOP_LISTEN":"хватит|стоп|перестань слушать",
    "STOP_TALKING":"остановись|прекрати говорить",
    "OPEN_SETTINGS":"открой параметры|открой настройки",
    "OPEN_FOLDER":"открой папку стенда",
    "OPEN_TASK_MANAGER":"открой диспетчер задач|запусти диспетчер задач",
    "WEATHER":"какая погода|что на улице|погода",
    "SCREENSHOT":"сделай скриншот|скрин экрана|снимок экрана|сделай снимок экрана",
    "VOLUME_UP":"сделай громче|прибавь звук|увеличь громкость",
    "VOLUME_DOWN":"сделай тише|убавь звук|уменьши громкость",
    "MUTE":"отключи звук|убери звук","UNMUTE":"верни звук|восстанови звук",
    "AUDIO_OUTPUT_TOGGLE":"переключи звук|переключи устройство звука",
    "AUDIO_OUTPUT_HEADPHONES":"переключи на наушники|звук в наушники",
    "AUDIO_OUTPUT_SPEAKERS":"переключи на колонки|звук на колонки",
    "MUSIC_PLAY":"запусти музыку|продолжи воспроизведение|продолжи музыку",
    "MUSIC_PAUSE":"пауза|поставь на паузу|останови музыку",
    "MUSIC_NEXT":"следующая песня|включи следующий трек",
    "MUSIC_PREV":"предыдущая песня|включи предыдущий трек",
    "MUSIC_RESTART":"с начала|начни сначала|включи трек сначала",
    "SHOW_IP":"мой ip|покажи ip|покажи мой ip",
    "SYSTEM_STATUS":"состояние системы|статус системы|проверь сервисы",
    "EMPTY_RECYCLE_BIN":"очисти корзину|очисти мусор",
    "LOCK_SCREEN":"заблокируй экран|заблокируй компьютер",
    "CLOSE_ACTIVE_WINDOW":"закрой активное окно",
    "ACTIVE_WINDOW_INFO":"что сейчас открыто|какое окно активно",
    "DICTATION_MODE_ON":"режим диктовки|включи режим диктовки",
    "DICTATION_MODE_OFF":"прекрати печать|останови печать|выключи режим диктовки|выйди из режима диктовки|закончи диктовку|останови диктовку",
    "PRESS_ENTER":"нажми enter|нажми энтер|новая строка",
    "PRESS_BACKSPACE":"удали символ|стереть символ|сотри последний символ",
    "PRESS_TAB":"нажми tab|нажми таб",
    "START_LEARNING":"начни обучение|режим обучения",
    "OPEN_DEVELOPER_TASK":"открой режим разработки|запусти режим разработки",
    "EXIT_SKYNETVS":"заверши свою работу|заверши работу скайнет|закрой скайнет",
    "RESTART_SKYNETVS":"перезапусти себя|перезапусти скайнет",
    "EXPORT_RECORDING":"сохрани копию записи",
    "RECORDING_MENTION":"найди запись экрана|найди аудиозапись",
}
DIRECT = {text:k for k,forms in FORMS.items() for text in forms.split("|")}
SUGGEST = {"GREET":"привет","TIMER_STATUS":"статус таймера","LIST_REMINDERS":"список напоминаний",
           "MUSIC_PLAY":"включи музыку","MUSIC_NEXT":"следующий трек","MUSIC_PREV":"предыдущий трек",
           "VOLUME_UP":"громче","VOLUME_DOWN":"тише","SYSTEM_STATUS":"статус системы",
           "SET_TIMER":"поставь таймер","MUTE":"выключи звук","UNMUTE":"включи звук",
           "MUSIC_PAUSE":"пауза","ACTIVE_WINDOW_INFO":"активное окно","STOP_TALKING":"замолчи",
           "STOP_LISTEN":"перестань слушать","WEATHER":"погода","MUSIC_RESTART":"трек сначала",
           "AUDIO_OUTPUT_TOGGLE":"переключи звук","AUDIO_OUTPUT_HEADPHONES":"звук в наушники",
           "AUDIO_OUTPUT_SPEAKERS":"звук на колонки","START_LEARNING":"режим обучения",
           "DICTATION_MODE_ON":"включи диктовку","DICTATION_MODE_OFF":"выключи диктовку"}


def normalize(text):
    return " ".join(text.lower().replace("ё","е").split()).removesuffix(".")


def parse(text,now=None):
    if not text.isprintable() or not 1<=len(text)<=256:
        return Intent("DENY")
    s = re.sub(r"^скайнет[, ]+","",normalize(text))
    s = re.sub(r"^пожалуйста[, ]+","",s)
    s = re.sub(r"[, ]+пожалуйста$","",s)
    if capture:=capture_request(s):
        return capture
    if s in DIRECT:
        skill = DIRECT[s]
        return Intent(skill,{"OPEN_SETTINGS":"system","OPEN_FOLDER":"lab"}.get(skill,""))
    if m:=re.fullmatch(r"(?:поставь |установи |сделай )?(?:звук|громкость) (?:на )?(100|[1-9]?[0-9])(?:%| процент(?:а|ов)?)?",s):
        return Intent("SET_VOLUME",m[1])
    if m:=re.fullmatch(r"(?:(?:поставь|установи|сделай) )?(?:звук|громкость) (?:на )?([а-я ]+?)(?: процент(?:а|ов)?)?",s):
        n = quantity(m[1])
        if n is not None and 0<=n<=100:
            return Intent("SET_VOLUME",str(n))
    if meaning:=temporal(s,now):
        return meaning
    original = " ".join(text.split()).removesuffix(".")
    original = re.sub(r"^скайнет[, ]+","",original,flags=re.I)
    original = re.sub(r"^пожалуйста[, ]+","",original,flags=re.I)
    original = re.sub(r"[, ]+пожалуйста$","",original,flags=re.I)
    if m:=re.fullmatch(r"(?:найди|поищи|ищи) (.{1,160}) на (?:ютубе|youtube)",original,re.I):
        return Intent("SEARCH_YOUTUBE",m[1])
    if m:=re.fullmatch(r"(?:найди|поищи|ищи) (на ютубе|на youtube|в интернете) (.{1,160})",original,re.I):
        return Intent("SEARCH_WEB" if m[1].lower()=="в интернете" else "SEARCH_YOUTUBE",m[2])

    if m:=re.fullmatch("(открой|запусти|покажи|закрой) (.+)",s):
        found = set()
        for domain,skill,prefix in [("APP","OPEN_APP","приложение "),("FOLDER","OPEN_FOLDER","папку "),
                                    ("SITE","OPEN_URL","сайт "),("SETTINGS","OPEN_SETTINGS","настройки ")]:
            if m[1]=="закрой":
                if domain!="APP":
                    continue
                skill = "CLOSE_APP"
            for e in ENTITIES[domain]:
                if domain=="FOLDER" and m[1]=="покажи":
                    continue
                names = {normalize(x) for x in [e["title"],*e["aliases"]]}
                if m[2] in names or m[2].removeprefix(prefix) in names:
                    found.add(Intent(skill,e["code"]))
        if found:
            return found.pop() if len(found)==1 else Intent("DENY")
    return interpret(s)


class Understanding:
    def __init__(self,model=None):
        self.model = model
        self.last = []

    def read(self,text,now=None):
        self.last = self.model.rank(text)[:3] if self.model else []
        return parse(text,now)

    def draft(self,text):
        self.last = self.model.rank(text)[:3] if self.model else []
        return self.suggestion(text)

    def suggestion(self,text):
        s = normalize(text)
        if (not self.last or not re.fullmatch("[а-яa-z ]{2,64}",s) or
                re.search(r"\b(не|нет|если|сказал\w*|говорил\w*|вместо|или|потом|нельзя|без|пример|цитата|и|но|чтобы|отмена|когда)\b",s)):
            return None
        if not 1<=len(s.split())<=6:
            return None
        label,p = self.last[0]
        if p>=0.48 and p-self.last[1][1]>=0.20:
            candidate = SUGGEST.get(label)
            if candidate and parse(candidate).skill==label:
                return candidate
