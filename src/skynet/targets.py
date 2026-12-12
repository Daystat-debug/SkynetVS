"""Resolve whole object phrases against the packaged catalogue. No device or network access."""
from collections import defaultdict
import json
from pathlib import Path
import re

from .intents import Intent


ENTITIES = json.loads(Path(__file__).with_name("entities.json").read_bytes())
ITEM = {e["code"]:e for section in ENTITIES.values() for e in section}
DOMAIN = {"OPEN_APP":"APP","CLOSE_APP":"APP","OPEN_URL":"SITE",
          "OPEN_FOLDER":"FOLDER","OPEN_SETTINGS":"SETTINGS"}
TYPE = {"приложение":"APP","программу":"APP","папку":"FOLDER","сайт":"SITE",
        "раздел настроек":"SETTINGS","раздел параметров":"SETTINGS"}
NAMES = defaultdict(set)
for kind,items in ENTITIES.items():
    for item in items:
        for name in [item["title"],*item["aliases"]]:
            NAMES[name.lower().replace("ё","е")].add((kind,item["code"]))
NAMES["папку стенда"].add(("FOLDER","lab"))
NAMES["стенда"].add(("FOLDER","lab"))
KNOWN = {row["url"].removeprefix("https://"):row["code"] for row in ENTITIES["SITE"]}


def hostname(s):
    """Literal DNS name only, no path, port, userinfo, escapes, IP or IDN conversion."""
    if not s.isascii() or not 4<=len(s)<=253:
        return False
    *parts,tld = s.split(".")
    return (bool(parts) and bool(re.fullmatch("[a-z]{2,24}",tld))
            and tld not in {"internal","local","localhost","lan","home","onion","arpa","corp"}
            and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",label)
                    and not label.startswith("xn--") for label in parts))


def sites(text):
    if not text.isascii():
        raise ValueError("invalid_site")
    entries = text.lower().split()
    if len(entries)>16 or any(not hostname(host) for host in entries):
        raise ValueError("invalid_site")
    return frozenset(entries)


def url(value,allowed):
    if value in ITEM and "url" in ITEM[value]:
        return ITEM[value]["url"]
    if value.startswith("host:"):
        host = value[5:]
        if hostname(host) and host in allowed:
            return "https://"+host
    raise ValueError("site_not_enabled")


def subject(s):
    for prefix,kind in TYPE.items():
        if s==prefix or s.startswith(prefix+" "):
            return kind,s[len(prefix):].strip()
    return None,s


def resolve(text,skills):
    kind,rest = subject(text)
    choices = {k:v for k,v in DOMAIN.items() if k in skills and (not kind or v==kind)}
    if not choices:
        return None
    if not rest:
        if kind and len(choices)==1:
            return Intent(next(iter(choices)))
        return None
    found = set()
    for skill,domain in choices.items():
        if domain=="SITE":
            host = rest.replace(" точка ",".")
            if hostname(host):
                # Never rewrite one literal host to another via a historical alias.
                found.add(Intent(skill,KNOWN.get(host,"host:"+host)))
                continue
        if domain=="FOLDER" and rest=="стенда" and not kind:
            continue
        variants = [rest,text] if kind else [rest]
        if domain=="SETTINGS" and rest.startswith(("настройки ","параметры ")):
            variants.append(rest.split(" ",1)[1])
        for variant in variants:
            for tag,code in NAMES.get(variant,()):
                if tag==domain:
                    found.add(Intent(skill,code))
    return found.pop() if len(found)==1 else None


def program_name(name):
    return bool(re.fullmatch("[а-я]{3,24}",name) and name not in NAMES and name not in
                {"нет","если","потом","отмена","открой","закрой","вместо","или","пример","запусти","нельзя"})


def paired_program(text):
    m = re.fullmatch(r"(?:(?:программу|приложение) )?по имени ([а-я]+)",text)
    if m and program_name(m[1]):
        return "pin:"+m[1]


def request(s):
    verb,_,body = s.partition(" ")
    if verb not in {"открой","запусти","покажи","включи","закрой","выключи"} or not body:
        return None
    body = body.removeprefix("пожалуйста ").removeprefix("мне ")
    if verb in {"открой","запусти","закрой"} and (code:=paired_program(body)):
        return Intent("CLOSE_APP" if verb=="закрой" else "OPEN_APP",code)
    if verb in {"закрой","выключи"}:
        return resolve(body,{"CLOSE_APP"})
    if verb=="включи":
        return resolve(body,{"OPEN_APP"})
    choices = {"OPEN_APP","OPEN_URL","OPEN_SETTINGS","OPEN_FOLDER"}
    if verb=="покажи" and body!="папку" and not body.startswith("папку "):
        choices.discard("OPEN_FOLDER")
    return resolve(body,choices)


def answer(skill,text):
    if skill not in DOMAIN:
        return None
    raw = " ".join(text.lower().replace("ё","е").split()).removesuffix(".")
    if skill in {"OPEN_APP","CLOSE_APP"} and (code:=paired_program(raw)):
        return Intent(skill,code)
    result = resolve(raw,{skill})
    return result if result and result.value else None


def draft(text,label):
    """Explicit requests need no model. An elliptical request needs independent agreement."""
    frame = re.fullmatch(r"(?:(?:можешь|можно|прошу|надо|нужно|хочу|мне нужно) (открыть|показать|запустить)"
                         r"|(откроешь|покажешь|запустишь|открой-ка)) (?:мне )?(.+)",text)
    brief = re.fullmatch(r"(?:мне бы|можно мне) (.+)",text)
    if not frame and not brief:
        return None
    verb = (frame[1] or frame[2]) if frame else ""
    target = resolve(frame[3] if frame else brief[1],set(DOMAIN)-{"CLOSE_APP"})
    if not target or target.value not in ITEM or brief and target.skill!=label:
        return None
    if verb.startswith("запуст") and target.skill!="OPEN_APP":
        return None
    if verb.startswith("пока") and (target.skill=="OPEN_APP" or target.value=="desktop"):
        return None
    return target
