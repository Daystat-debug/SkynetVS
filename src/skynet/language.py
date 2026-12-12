"""Independent acceptance of complete commands. Model scores can suggest, never grant."""
import json
from pathlib import Path
import re

from .intents import Intent,interpret
from .kernel.language import NUMBERS

ENTITIES = json.loads(Path(__file__).with_name("entities.json").read_bytes())
ITEM = {e["code"]:e for section in ENTITIES.values() for e in section}
FORMS = {
    "GREET":"здравствуй|добрый день|ты тут|алло",
    "TIMER_STATUS":"сколько осталось на таймере|сколько осталось до конца таймера|проверь таймер",
    "LIST_REMINDERS":"какие у меня напоминания|покажи мои напоминания",
    "CANCEL_REMINDER":"отмени последнее напоминание|удали последнее напоминание",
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
    "DICTATION_MODE_OFF":"прекрати печать|останови печать|выключи режим диктовки",
    "PRESS_ENTER":"нажми enter|нажми энтер|новая строка",
    "PRESS_BACKSPACE":"удали символ|стереть символ|сотри последний символ",
    "PRESS_TAB":"нажми tab|нажми таб",
    "START_LEARNING":"начни обучение|режим обучения",
    "OPEN_DEVELOPER_TASK":"открой режим разработки|запусти режим разработки",
    "EXIT_SKYNETVS":"заверши свою работу|заверши работу скайнет|закрой скайнет",
    "RESTART_SKYNETVS":"перезапусти себя|перезапусти скайнет",
    "START_SCREEN_RECORDING":"запусти запись экрана|запусти видеозапись экрана|начни запись экрана",
    "START_AUDIO_RECORDING":"запусти запись звука|запусти аудиозапись|начни запись звука",
    "STOP_RECORDING":"останови запись|останови запись экрана|останови запись звука",
    "RECORDING_MENTION":"найди запись экрана|найди аудиозапись",
}
DIRECT = {text:k for k,forms in FORMS.items() for text in forms.split("|")}
SUGGEST = {"GREET":"привет","TIMER_STATUS":"статус таймера","LIST_REMINDERS":"список напоминаний",
           "MUSIC_PLAY":"включи музыку","MUSIC_NEXT":"следующий трек","MUSIC_PREV":"предыдущий трек",
           "VOLUME_UP":"громче","VOLUME_DOWN":"тише","SYSTEM_STATUS":"статус системы",
           "SET_TIMER":"поставь таймер","MUTE":"выключи звук","UNMUTE":"включи звук",
           "MUSIC_PAUSE":"пауза","ACTIVE_WINDOW_INFO":"активное окно"}


def normalize(text):
    return " ".join(text.lower().replace("ё","е").split()).removesuffix(".")


def parse(text):
    if not text.isprintable() or not 1<=len(text)<=256:
        return Intent("DENY")
    s = re.sub(r"^скайнет[, ]+","",normalize(text))
    s = re.sub(r"^пожалуйста[, ]+","",s)
    s = re.sub(r"[, ]+пожалуйста$","",s)
    if s in DIRECT:
        skill = DIRECT[s]
        return Intent(skill,{"OPEN_SETTINGS":"system","OPEN_FOLDER":"lab"}.get(skill,""))
    if m:=re.fullmatch(r"(?:поставь |установи |сделай )?(?:звук|громкость) (?:на )?(100|[1-9]?[0-9])(?:%| процент(?:а|ов)?)?",s):
        return Intent("SET_VOLUME",m[1])
    original = " ".join(text.split()).removesuffix(".")
    original = re.sub(r"^скайнет[, ]+","",original,flags=re.I)
    original = re.sub(r"^пожалуйста[, ]+","",original,flags=re.I)
    original = re.sub(r"[, ]+пожалуйста$","",original,flags=re.I)
    if m:=re.fullmatch(r"(?:найди|поищи|ищи) (.{1,160}) на (?:ютубе|youtube)",original,re.I):
        return Intent("SEARCH_YOUTUBE",m[1])
    if m:=re.fullmatch(r"(?:найди|поищи|ищи) (на ютубе|на youtube|в интернете) (.{1,160})",original,re.I):
        return Intent("SEARCH_WEB" if m[1].lower()=="в интернете" else "SEARCH_YOUTUBE",m[2])
    if m:=re.fullmatch(r"напомни (?:мне )?(?:через (\w+) (минут[уы]?|час[а-я]*) (.+)|(.+) через (?:(\w+) )?(минут[уы]?|час[а-я]*))",s):
        n = m[1] or m[5] or "1"
        amount = int(n) if re.fullmatch("[0-9]{1,4}",n) else NUMBERS.get(n,0)
        unit = m[2] or m[6]
        body = m[3] or m[4]
        if unit in ("час","часа","часов"):
            amount *= 60
        elif unit.startswith("час"):
            return Intent("DENY")
        if 1<=amount<=9999 and 1<=len(body)<=120:
            return Intent("CREATE_REMINDER",f"{amount} {body}")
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

    def read(self,text):
        self.last = self.model.rank(text)[:3] if self.model else []
        return parse(text)

    def suggestion(self,text):
        if not self.last or re.search(r"\b(не|нет|если|сказал|вместо|или|потом|нельзя|без)\b",normalize(text)):
            return None
        label,p = self.last[0]
        if p>=0.48 and p-self.last[1][1]>=0.20:
            return SUGGEST.get(label)
