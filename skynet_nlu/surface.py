"""Source atoms, no choice of predicate or argument roles."""
import re

from skynet_v2.composition.observation import Atom, Input, Frame, OPEN, CLOSE, SET, STOP, TOKEN
from skynet_v2.semantics import NAMES, NUM, EXTRA, IMPERATIVE, UNITS

CATALOG = tuple((name, uid) for uid, names in NAMES.items() for name in names)
VALUES = dict(NUM, семьдесят=70, восемьдесят=80, девяносто=90, сто=100,
              двести=200, триста=300, четыреста=400, пятьсот=500, шестьсот=600,
              семьсот=700, восемьсот=800, девятьсот=900)
SCALES = dict(UNITS, сек=1, мин=60, ч=3600)
FIXED = {"полчаса":1800, "полминуты":30, "четверть часа":900, "полтора часа":5400,
         "полторы минуты":90, "половину часа":1800, "половину минуты":30,
         "час с половиной":5400, "минуту с половиной":90, "час с четвертью":4500}
MARKS = {
    "quote": '" « » “ ” „ ‘ ’ цитата напиши повтори произнеси скажи запиши'.split()+["'"],
    "question": "? когда как зачем почему ли что".split(),
    "condition": "если когда вдруг пока после".split(),
    "compound": ["затем", ";"],
    "courtesy": ["пожалуйста", "прошу", "мне", "сейчас", "сразу", "плиз",
                 "будь добр", "будь добра", "будьте добры", "будь любезен", "будь любезна"],
    "neg": ["не"], "contrast": ["а"], "join": ["и"], "prep": ["на"],
    "noun": ["приложение","программу"], "object_of": ["работу приложения","работу программы"],
    "timer": ["таймер","обратный отсчет","отсчет"],
    "prompt": ["давай","давайте"], "now": ["прямо сейчас"],
}
LABELS = {w:k for k, words in MARKS.items() for w in words}
# Morphological license and semantic valency are distinct. Some verbs take two object types.
FORMS = {}
for skills, verbs in [
        ((OPEN,), "открой открыть открывай открывать"),
        ((CLOSE,), "закрой закрыть закрывай закрывать заверши завершить завершай завершать"),
        ((OPEN,SET), "запусти запустить запускай запускать включи включить включай включать"),
        ((CLOSE,STOP), "выключи выключить выключай выключать останови остановить останавливай останавливать"),
        ((SET,), "поставь поставить ставь ставить установи установить устанавливай устанавливать "
                 "задай задать заведи завести заводи заводить начни начать создай создать"),
        ((STOP,), "отмени отменить отменяй отменять убери убрать сбрось сбросить "
                 "удали удалить отключи отключить прерви прервать прекрати прекратить"),
        ((SET,), "отсчитай отсчитать")]:
    for v in verbs.split():
        inf = v.endswith("ть") or v=="завести"
        FORMS[v] = (skills, inf)
        if not inf:
            FORMS[v+"те"] = (skills, False)
JOINT = dict(zip("откроем закроем запустим включим выключим завершим остановим поставим "
                 "установим отменим сбросим заведем начнем отключим уберем".split(),
                 "открой закрой запусти включи выключи заверши останови поставь "
                 "установи отмени сбрось заведи начни отключи убери".split()))
for form,base in JOINT.items():
    FORMS[form] = FORMS[base]
AUX = {phrase: skill for phrase, skill in EXTRA.items() if skill != STOP}


def fixed(words):
    """The seven A0 auxiliary controls remain exact, isolated capabilities."""
    if not words:
        return None
    deny = words[0] == "не"
    w = words[1:] if deny else words
    if not w:
        return None
    verb = IMPERATIVE.get(w[0],w[0]) if deny else w[0]
    skill = AUX.get(" ".join([verb,*w[1:]]))
    return Frame("deny" if deny else "request",skill) if skill else None


def lex(text, catalog):
    if type(text) is not str or not 0 < len(text) <= 256:
        raise ValueError("text")
    aliases = {}
    reserved = set(FORMS) | set(VALUES) | set(SCALES) | set(LABELS) | set(FIXED)
    reserved.update("потом завтра нельзя нет или надо нужно кроме без вместо только никогда".split())
    for name, uid in catalog:
        parts = name.split()
        if (type(uid) is not str or not uid or not 1 <= len(parts) <= 4 or
                any(t in reserved or not re.fullmatch("[а-яa-z]+",t) for t in parts)):
            raise ValueError("alias")
        aliases.setdefault(name,set()).add(uid)
    tokens = list(TOKEN.finditer(text))
    words = [t[0].lower().replace("ё","е") for t in tokens]
    atoms = []
    i = 0
    while i < len(words):
        j = min(i+4,len(words))
        while j > i+1:
            w = " ".join(words[i:j])
            if w in aliases or w in LABELS or w in FIXED:
                break
            j -= 1
        w = " ".join(words[i:j])
        kind, values = LABELS.get(w,"word"), ()
        if w in aliases:
            kind, values = "app", tuple(sorted(aliases[w]))
        elif w in FIXED:
            kind, values = "fixed", (FIXED[w],)
        elif w in SCALES:
            kind, values = "unit", (SCALES[w],)
        elif w in VALUES or re.fullmatch("[1-9][0-9]{0,4}",w):
            kind, values = "number", (VALUES[w] if w in VALUES else int(w),)
        elif (w=="-" and i and words[i-1] in FORMS and j<len(words) and words[j]=="ка"
              and tokens[i-1].end()==tokens[i].start() and tokens[i].end()==tokens[j].start()):
            j += 1
            kind, w = "particle","-ка"
        elif w == "," or (w in {".","!"} and j == len(words)):
            kind = "punct"
        atoms.append(Atom(kind,tokens[i].start(),tokens[j-1].end(),w,values))
        i = j
    if not 0 < len(atoms) <= 40:
        raise ValueError("atoms")
    return tuple(atoms)


def boundary(x, atoms):
    if x.mode != "command":
        return "dictation"
    if len(x.variants)>5 or any(lex(v,x.catalog)!=atoms for v in x.variants):
        return "conflict"
    for kind in ("quote","question","condition","compound"):
        if any(a.kind == kind for a in atoms):
            return kind
    return ""
