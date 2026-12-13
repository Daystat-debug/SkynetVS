"""Keep the destination explicit and the user's query separate from commands."""
import re
from .intents import Intent


PROVIDERS = {"SEARCH_WEB":"Google","SEARCH_YOUTUBE":"YouTube"}
SITE = r"(?:в интернете|в гугле|в google|на ютубе|на youtube)"
LOCATION = re.compile(rf"(?<!\w){SITE}(?!\w)",re.I)


# Imperative and indirect search heads open a scope. A noun inside the topic
# cannot be promoted to a command, even when the local policy rejects the search.
HEAD = re.compile(r"(?:найди|поищи|ищи|поиск|(?:помоги|можешь|можно|хочу|нужно) (?:найти|поискать))\b",re.I)
OBJECT = re.compile(r"\b(?:найди|найти|поищи|поиск\w*|ищи|погугли\w*|загугли\w*|"
                    r"расскажи|объясни|объясните|поясни|переведи|процитируй|напомни\w*|"
                    r"что (?:значит|такое|означает)|как (?:работает|сделать|настроить)|"
                    r"информаци\w* о|стать\w* о|инструкци\w* по)\b",re.I)
LOCAL = re.compile(r"\b(?:напомин\w*|заметк\w*|событи\w*|таймер\w*|контакт\w*|телефон\w*|"
                   r"мо[йяиеёю]\w*|меня|личн\w*|запис\w*|аудиозапис\w*|видеозапис\w*|"
                   r"папк\w*|файл\w*|документ\w*|парол\w*|ключ\w*|почт\w*|письм\w*|"
                   r"блокнот\w*|номер\w*|реквизит\w*|паспорт\w*|кошел\w*|профил\w*|"
                   r"переписк\w*|смс|домашн\w*|фото\w*|календар\w*|"
                   r"диск\w*|рабочем столе|компьютере|локальн\w*|истори\w*|сообщени\w*|"
                   r"чате|чаты|архив\w*|галере\w*|избранн\w*)\b",re.I)
AMBIGUOUS = re.compile(r"\b(?:не|нет|ни|если|вместо|кроме|только|или|либо|потом|затем|но|"
                       r"отмени|отмена|подтверждаю|да|без|открой|закрой|включи|выключи|"
                       r"скажи|покажи|запусти|удали|отправь|поставь|передай|пожалуйста|"
                       r"интернет\w*|google|гугл\w*|ютуб\w*|youtube|яндекс\w*|yandex|bing)\b",re.I)


def topic(text):
    """Only ask for a destination. Preserve the literal payload, including case and punctuation."""
    if not text.isprintable() or not 1<=len(text)<=256:
        return None
    s = re.sub(r"^(?:скайнет[, ]+)?(?:пожалуйста[, ]+)?","",text.strip(),flags=re.I)
    m = HEAD.match(s)
    if not m or not s[m.end():].startswith(" "):
        return None
    payload = re.sub("^мне +","",s[m.end():].strip(),flags=re.I)
    if (not query(payload) or not re.search(r"\w",payload) or payload.lower() in {"мне","это","что","где","адрес","имя","фамилию","код"}
            or LOCAL.search(payload) or AMBIGUOUS.search(payload) or LOCATION.search(payload)
            or re.search(r"[:/\\@]|^\W*и\b|\bи\W*$",payload,re.I)):
        return None
    return payload


def protected(text):
    return bool(OBJECT.search(text))


def destination(text):
    answer = " ".join(text.lower().split()).removesuffix(".")
    if answer in {"гугл","google","в гугле","в google","в интернете"}:
        return "SEARCH_WEB"
    if answer in {"ютуб","youtube","на ютубе","на youtube"}:
        return "SEARCH_YOUTUBE"


def query(text):
    return 1<=len(text)<=160 and text.isprintable() and bool(text.strip())


def request(original):
    if m:=re.fullmatch(r"(погугли|загугли|(?:ютуб|youtube) поиск)(?: (.+))?",original,re.I):
        value = m[2] or ""
        if LOCATION.search(value) or value and not query(value):
            return Intent("DENY")
        return Intent("SEARCH_YOUTUBE" if " " in m[1] else "SEARCH_WEB",value)
    m = re.fullmatch(r"(?:найди|поищи|ищи|поиск) (.+)",original,re.I)
    if not m:
        return None
    body = m[1]
    matches = list(LOCATION.finditer(body))
    if not matches:
        return None
    if len(matches)!=1:
        return Intent("DENY")
    loc = matches[0]
    if loc.start()==0:
        value = body[loc.end():]
        if value and not value.startswith(" "):
            return Intent("DENY")
    elif loc.end()==len(body) and body[loc.start()-1]==" ":
        value = body[:loc.start()]
    else:
        return Intent("DENY")
    skill = "SEARCH_WEB" if loc[0].lower().startswith("в ") else "SEARCH_YOUTUBE"
    value = value.strip()
    if not value:
        return Intent(skill)
    if loc.start() and re.search(r"\b(?:не|или|но|и|а|кроме|только|без|вместо|ни)\W*$",value,re.I):
        return Intent("DENY")
    if not query(value):
        return Intent("DENY")
    return Intent(skill,value)


def answer(provider,text):
    # A bare "yes", a cancellation or a new command is never a search reply.
    m = re.fullmatch(r"запрос +(.+)",text.strip(),re.I)
    if provider in PROVIDERS and m and query(m[1]):
        return Intent(provider,m[1])
