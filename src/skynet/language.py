"""Independent acceptance of complete commands. Model scores can suggest, never grant."""
import re

from . import targets,search
from .intents import Intent,ReminderQuery,interpret
from .temporal import temporal,quantity
from .recording import request as capture_request
from .media_phrases import request as media_request

FORMS = {
    "GREET":"здравствуй|добрый день|ты тут|алло",
    "TIMER_STATUS":"сколько осталось на таймере|сколько осталось до конца таймера|проверь таймер",
    "LIST_REMINDERS":"какие у меня напоминания|покажи мои напоминания",
    "CANCEL_REMINDER":"отмени напоминание",
    "STOP_LISTEN":"хватит|стоп|перестань слушать",
    "STOP_TALKING":"прекрати говорить",
    "OPEN_SETTINGS":"открой параметры|открой настройки",
    "OPEN_FOLDER":"открой папку стенда",
    "OPEN_TASK_MANAGER":"открой диспетчер задач|запусти диспетчер задач",
    "WEATHER":"какая погода|что на улице|погода",
    "SCREENSHOT":"сделай скриншот|скрин экрана|снимок экрана|сделай снимок экрана",
    "MUTE":"отключи звук|убери звук|заглуши звук","UNMUTE":"верни звук|восстанови звук|разблокируй звук",
    "AUDIO_OUTPUT_TOGGLE":"переключи звук|переключи устройство звука",
    "AUDIO_OUTPUT_HEADPHONES":"переключи на наушники|звук в наушники",
    "AUDIO_OUTPUT_SPEAKERS":"переключи на колонки|звук на колонки",
    "MUSIC_PLAY":"запусти музыку|продолжи воспроизведение|продолжи музыку",
    "MUSIC_PAUSE":"пауза|поставь на паузу|останови музыку",
    "MUSIC_NEXT":"следующая песня|включи следующий трек",
    "MUSIC_PREV":"предыдущая песня|включи предыдущий трек",
    "MUSIC_RESTART":"с начала|начни сначала",
    "SYSTEM_STATUS":"состояние системы|статус системы|проверь сервисы",
    "EMPTY_RECYCLE_BIN":"очисти корзину|очисти мусор",
    "LOCK_SCREEN":"заблокируй экран|заблокируй компьютер",
    "CLOSE_ACTIVE_WINDOW":"закрой выбранное окно",
    "ACTIVE_WINDOW_INFO":"что сейчас открыто|какое окно активно",
    "DICTATION_MODE_ON":"режим диктовки|режим ввода текста",
    "DICTATION_MODE_OFF":"прекрати печать|останови печать|выключи режим диктовки|выйди из режима диктовки|закончи диктовку|останови диктовку",
    "PRESS_ENTER":"новая строка|перенос строки|enter|энтер",
    "PRESS_TAB":"таб|tab",
    "START_LEARNING":"начни обучение|режим обучения",
    "OPEN_DEVELOPER_TASK":"открой режим разработки|запусти режим разработки",
    "EXIT_SKYNETVS":"заверши свою работу|заверши работу скайнет|закрой скайнет",
    "RESTART_SKYNETVS":"перезапусти себя|перезапусти скайнет|перезапусти помощник|перезапусти помощника|перезагрузи скайнет|перезагрузи помощник|перезагрузи помощника|перезапустись|перезагрузись",
    "EXPORT_RECORDING":"сохрани копию записи",
    "RECORDING_MENTION":"найди запись экрана|найди аудиозапись",
}
DIRECT = {text:k for k,forms in FORMS.items() for text in forms.split("|")}
SUGGEST = {"GREET":"привет","TIMER_STATUS":"статус таймера","LIST_REMINDERS":"список напоминаний",
           "MUSIC_PLAY":"включи музыку","MUSIC_NEXT":"следующий трек","MUSIC_PREV":"предыдущий трек",
           "VOLUME_UP":"громче","VOLUME_DOWN":"тише","SYSTEM_STATUS":"статус системы",
           "MUTE":"выключи звук","UNMUTE":"включи звук",
           "MUSIC_PAUSE":"пауза","ACTIVE_WINDOW_INFO":"активное окно","STOP_TALKING":"замолчи",
           "STOP_LISTEN":"перестань слушать","MUSIC_RESTART":"трек сначала",
           "AUDIO_OUTPUT_TOGGLE":"переключи звук","AUDIO_OUTPUT_HEADPHONES":"звук в наушники",
           "AUDIO_OUTPUT_SPEAKERS":"звук на колонки","START_LEARNING":"режим обучения"}


def normalize(text):
    return " ".join(text.lower().replace("ё","е").split()).removesuffix(".")


# Verb + complete object, with no free remainder. Object types constrain the action.
MODES = {
    "диктовку":"dictation", "режим диктовки":"dictation","режим ввода текста":"dictation",
    "голосовой ввод":"dictation","ввод текста голосом":"dictation","печать голосом":"dictation",
    "режим обучения":"lesson","обучение":"lesson","обучение командам":"lesson",
    "музыку":"music","воспроизведение":"music",
}
START = {"начни","включи","запусти","открой","возобнови","продолжи"}
END = {"останови","заверши","прекрати","выключи","отключи","закрой"}


def operation(s):
    verb,_,subject = s.partition(" ")
    mode = MODES.get(subject)
    if s=="остановись":
        # The corpus calls this a speech stop. The release also used it to end
        # command reception. Only the owner of the actual streams can resolve it.
        return Intent("STOP_TALKING","context")
    if mode=="dictation":
        if verb in START-{"открой"}:
            return Intent("DICTATION_MODE_ON")
        if verb in END:
            return Intent("DICTATION_MODE_OFF")
    if mode=="lesson" and verb in START:
        return Intent("START_LEARNING")
    if (verb=="перезапусти" and subject in ("музыку","трек") or
            re.fullmatch(r"(?:начни|включи) (?:трек|музыку) (?:заново|сначала)",s)):
        return Intent("MUSIC_RESTART")
    if mode=="music":
        if verb in START-{"открой"}:
            return Intent("MUSIC_PLAY")
        if verb in {"останови","приостанови"}:
            return Intent("MUSIC_PAUSE")
    if verb=="выйди" and subject in ("из режима диктовки","из режима ввода текста"):
        return Intent("DICTATION_MODE_OFF")
    if verb=="перейди" and subject=="в режим обучения":
        return Intent("START_LEARNING")
    if verb=="громкость" and subject in ("вверх","вниз"):
        return Intent("VOLUME_UP" if subject=="вверх" else "VOLUME_DOWN")
    if subject in ("звук","звука","громкость","громкости"):
        if verb in ("увеличь","добавь","прибавь","подними"):
            return Intent("VOLUME_UP")
        if verb in ("уменьши","убавь","понизь","снизь"):
            return Intent("VOLUME_DOWN")
    if m:=re.fullmatch(r"сделай (?:(?:звук|громкость) )?(?:по)?(громче|тише)",s):
        return Intent("VOLUME_UP" if m[1]=="громче" else "VOLUME_DOWN")
    if m:=re.fullmatch(r"(?:включи |поставь |переключи на )?"
                       r"(следующ|предыдущ|прошл)(?:ий трек|ый трек|ую песню|ая песня|ая композиция|ую композицию)",s):
        return Intent("MUSIC_NEXT" if m[1]=="следующ" else "MUSIC_PREV")
    if s=="ввод":
        return Intent("PRESS_ENTER","dictation")
    if m:=re.fullmatch(r"(?:нажми (?:клавишу )?|вставь )(enter|энтер|таб|tab|табуляцию|backspace|бэк ?сп[еэа]йс)",s):
        key = m[1]
        if verb=="вставь" and key not in ("табуляцию","таб","tab"):
            return None
        return Intent("PRESS_ENTER" if key in ("enter","энтер") else
                      "PRESS_TAB" if key in ("таб","tab","табуляцию") else "PRESS_BACKSPACE")
    if verb in ("сотри","удали","стереть") and subject in ("символ","последний символ","последнюю букву"):
        return Intent("PRESS_BACKSPACE")
    if s=="сколько времени осталось на таймере":
        return Intent("TIMER_STATUS")
    if verb in ("покажи","проверь") and subject in ("таймер","статус таймера","остаток таймера"):
        return Intent("TIMER_STATUS")
    if verb in ("проверь","покажи") and re.fullmatch(
            r"(?:(?:состояние|статус|работоспособность) (?:системы|сервисов)|систему|сервисы)",subject):
        return Intent("SYSTEM_STATUS")
    if re.fullmatch(r"(?:диагностика|состояние|статус|отчет о состоянии) (?:системы|сервисов)",s):
        return Intent("SYSTEM_STATUS")


def forecast(s):
    # This provider returns current conditions. Never drop a requested place or future date.
    m = re.fullmatch(r"(?:(?:скажи|расскажи|покажи) )?(?:какая )?(?:сейчас )?погод[ау]"
                     r"(?: (?:сегодня|сейчас))?(?: (?:в|во) ([а-яa-z-]{2,40}(?: [а-яa-z-]{2,20})?))?",s)
    if not m:
        return None
    city = m[1] or ""
    if city and (not re.fullmatch(r"[а-яa-z]+(?:[ -][а-яa-z]+)*",city) or
                 re.search(r"\b(?:сегодня|сейчас|утром|вечером|днем|ночью|завтра|вчера|выходные|пятницу|"
                           r"городе|другом|моем|году|или|но|не|потом|открой|закрой|скажи|включи)\b",city)):
        return Intent("DENY")
    return Intent("WEATHER",city)


def address_request(s):
    # The scope must come from this utterance. Do not send an unspecific request online.
    m = re.fullmatch(r"(?:(?:покажи|скажи|назови|определи|какой(?: у меня)?) )?(?:мой )?"
                     r"(?:(внешний|публичный|наружный|локальный|внутренний) )?"
                     r"(?:ip|ай ?пи)(?:[ -]адрес)?\??",s)
    if m:
        return Intent("SHOW_IP","public" if m[1] in ("внешний","публичный","наружный") else "local")


# Only these field operations can be selected locally while reviewing dictation.
# Edited text never goes through command recognition.
FIELD_ACTIONS = {
    "APPEND_DRAFT": "Вставить текст",
    "PRESS_ENTER": "Перенос строки",
    "PRESS_TAB": "Табуляция",
    "PRESS_BACKSPACE": "Удалить выделение или предыдущий символ",
    "DICTATION_MODE_OFF": "Завершить диктовку",
}


def dictated(text):
    literal = re.fullmatch(r"буквально +(.+)",text,re.I)
    if literal:
        return Intent("APPEND_DRAFT",literal[1])
    command = parse(text)
    if command.skill in FIELD_ACTIONS or command.skill in ("STOP_TALKING","STOP_LISTEN","STOP_RECORDING"):
        return command
    return Intent("APPEND_DRAFT",text)


def reminder_day_request(s,now=None):
    from datetime import datetime,timedelta
    m = re.fullmatch(
        r"(?:какие (?:у меня )?напоминания|список напоминаний|мои напоминания|напоминания)"
        r" на (сегодня|завтра|послезавтра)(?: про (.+))?",
        s.removesuffix("?"),
    )
    if not m:
        return None
    day_word,phrase = m.groups()
    if phrase is not None and (not 1<=len(phrase)<=120 or
            not re.fullmatch(r"[а-яa-z0-9]+(?:[ -][а-яa-z0-9]+)*",phrase) or
            re.search(r"\b(?:не|нет|ни|если|или|либо|кроме|все|всех|вместо|но|потом|затем|"
                      r"пример|цитата|сказа\w*|отмени|удали|сними|да|про|и)\b",phrase)):
        return Intent("DENY")
    try:
        today = (datetime.fromtimestamp(now) if now is not None else datetime.now()).date()
        day = (today+timedelta(days=("сегодня","завтра","послезавтра").index(day_word))).isoformat()
    except (OverflowError,ValueError,OSError):
        return Intent("DENY")
    return Intent("LIST_REMINDERS",ReminderQuery(phrase or "",day,False))


def browser_search_request(original):
    if (re.fullmatch(r"(?:найди|поищи|ищи|поиск) .+",original,re.I)
            and re.search(r"(?<!\w)в браузере(?!\w)",original,re.I)):
        return search.request(re.sub(r"(?<!\w)в браузере(?!\w)","в интернете",original,flags=re.I))
    return None


def parse(text,now=None):
    if not text.isprintable() or not 1<=len(text)<=256:
        return Intent("DENY")
    s = re.sub(r"^скайнет[, ]+","",normalize(text))
    s = re.sub(r"^пожалуйста[, ]+","",s)
    s = re.sub(r"[, ]+пожалуйста$","",s)
    if intent:=operation(s) or forecast(s) or address_request(s):
        return intent
    if capture:=capture_request(s):
        return capture
    if reminder_day:=reminder_day_request(s,now):
        return reminder_day
    if m:=re.fullmatch(r"(?:сделай )?(?:скриншот|снимок) (выбранного окна|основного экрана|всех экранов|всего рабочего стола)",s):
        return Intent("SCREENSHOT",{"выбранного окна":"window","основного экрана":"primary"}.get(m[1],"all"))
    if s=="закрой активное окно":
        return Intent("CLOSE_ACTIVE_WINDOW","foreground")
    if s in DIRECT:
        skill = DIRECT[s]
        return Intent(skill,{"OPEN_SETTINGS":"system","OPEN_FOLDER":"lab"}.get(skill,""))
    if m:=re.fullmatch(r"(?:поставь |установи |сделай )?(?:звук|громкость) (?:на )?(100|[1-9]?[0-9])(?:%| процент(?:а|ов)?)?",s):
        return Intent("SET_VOLUME",m[1])
    if m:=re.fullmatch(r"(?:(?:поставь|установи|сделай) )?(?:звук|громкость) (?:на )?([а-я ]+?)(?: процент(?:а|ов)?)?",s):
        n = quantity(m[1])
        if n is not None and 0<=n<=100:
            return Intent("SET_VOLUME",str(n))
    if s in {"установи громкость","поставь громкость","выставь громкость"}:
        return Intent("SET_VOLUME")
    if meaning:=temporal(s,now):
        return meaning
    original = " ".join(text.split()).removesuffix(".")
    original = re.sub(r"^скайнет[, ]+","",original,flags=re.I)
    original = re.sub(r"^пожалуйста[, ]+","",original,flags=re.I)
    original = re.sub(r"[, ]+пожалуйста$","",original,flags=re.I)
    if intent:=browser_search_request(original):
        return intent
    if intent:=search.request(original):
        return intent

    if command:=targets.request(s):
        return command
    if media:=media_request(s):
        return media
    res = interpret(s)
    if res.skill!="DENY":
        return res
    if m:=re.fullmatch(r"(?:напиши|напечатай|введи текст) +(.+)",original,re.I):
        body = m[1].strip()
        if body:
            return Intent("APPEND_DRAFT",body)
    return res


def interpret_request(text,now=None):
    """Direct skill or an incomplete question. A query without a provider has no action label."""
    intent = parse(text,now)
    if intent.skill=="DENY" and (topic:=search.topic(text)):
        return Intent("ASK_PROVIDER",topic)
    return intent


class Understanding:
    def __init__(self,model=None):
        self.model = model
        self.last = []

    def read(self,text,now=None):
        self.last = self.model.rank(text)[:3] if self.model else []
        return interpret_request(text,now)

    def draft(self,text):
        self.last = self.model.rank(text)[:3] if self.model else []
        return self.suggestion(text)

    def choice(self,text):
        """One shared display threshold. Ranking never supplies an argument or a permit."""
        if not self.model or search.protected(text):
            self.last = []
            return None
        self.last = self.model.rank(text)[:3]
        return self.confident()

    def confident(self):
        if len(self.last)>=2:
            label,p = self.last[0]
            if p>=0.48 and p-self.last[1][1]>=0.20:
                return label

    def suggestion(self,text):
        if search.protected(text):
            return None
        s = normalize(text).removesuffix("?")
        if (not re.fullmatch("[а-яa-z -]{2,64}",s) or
                re.search(r"\b(не|нет|если|сказал\w*|говорил\w*|вместо|или|потом|нельзя|без|пример|цитата|и|но|чтобы|отмена|когда)\b",s)):
            return None
        if not 1<=len(s.split())<=6:
            return None
        label = self.confident()
        if item:=targets.draft(s,label):
            candidate = "открой "+targets.ITEM[item.value]["title"]
            return candidate if parse(candidate)==item else None
        if (not label or label in targets.DOMAIN or not compatible(label,s) or "-" in s
                or s.startswith(("можно мне ","мне бы ","откроешь ","покажешь ","запустишь "))):
            return None
        candidate = SUGGEST.get(label)
        if not candidate or parse(candidate).skill!=label:
            return None
        # The closed audio and media forms above already account for the whole request.
        # For free paraphrases, never erase an unsupported part of the source phrase.
        if not label.startswith(("AUDIO_OUTPUT","MUSIC_")) and label not in {"MUTE","UNMUTE"}:
            body = " ".join(text.lower().split()).removesuffix(".").removesuffix("?")
            body = re.sub(r"^(?:скайнет )?(?:(?:можно|пожалуйста) )?","",body)
            if not self.model or not self.model.supports_words(body,label):
                return None
        return candidate


def compatible(label,s):
    # No replacement of explicit slots by defaults, or of one operation by its opposite.
    if re.search(r"\b(?:секунд\w*|минут\w*|час\w*|процент\w*|завтра|послезавтра|запис\w*|"
                 r"отмен\w*|удал\w*|запрет\w*|перестань|против|кроме|друг\w*)\b",s):
        return False
    if label.startswith("AUDIO_OUTPUT"):
        return bool(re.fullmatch(r"(?:смени|переключи|выведи|включи) (?:звук |вывод )?(?:на |в )?"
                                 r"(?:наушники|колонки|устройство вывода|аудио|вывод звука)",s)) and (
            ("наушники" in s)==(label=="AUDIO_OUTPUT_HEADPHONES") and
            ("колонки" in s)==(label=="AUDIO_OUTPUT_SPEAKERS"))
    if label in ("VOLUME_UP","VOLUME_DOWN"):
        up = re.search(r"\b(?:громче|погромче|прибавь|вверх|увеличь|добавь)\b",s)
        down = re.search(r"\b(?:тише|потише|убавь|вниз|уменьши)\b",s)
        return (bool(up)!=bool(down) and bool(up)==(label=="VOLUME_UP")
                and not re.search(r"\b(?:музык\w*|плеер\w*|микрофон\w*|телевизор\w*)\b",s))
    if label in ("MUTE","UNMUTE"):
        return s in ({"мут","тишина","mute"} if label=="MUTE" else {"убери мут","unmute"})
    if label.startswith("MUSIC_"):
        return s in {"MUSIC_PLAY":{"играй музыку","play music"},"MUSIC_PAUSE":{"пауза музыку","стоп музыка","pause music"},
                     "MUSIC_PREV":{"прошлый трек","prev"},"MUSIC_NEXT":{"переключи песню","переключи трек","next"},
                     "MUSIC_RESTART":{"в начало трека","перемотай в начало","начни трек заново"}}.get(label,())
    return True
