"""Keep the destination explicit and the user's query separate from commands."""
import re
from .intents import Intent


PROVIDERS = {"SEARCH_WEB":"Google","SEARCH_YOUTUBE":"YouTube"}
SITE = r"(?:в интернете|в гугле|в google|на ютубе|на youtube)"
LOCATION = re.compile(rf"(?<!\w){SITE}(?!\w)",re.I)


def query(text):
    return 1<=len(text)<=160 and text.isprintable() and bool(text.strip())


def request(original):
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
