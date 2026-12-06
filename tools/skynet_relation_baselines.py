"""Core 0.38 lab. Fixed vocabulary, exact recall and whole-question nearest neighbour."""
from collections import Counter
from functools import lru_cache
from math import log, sqrt
import re

from skynet_learned_relation import FIELDS, spans


def normalize(text):
    return " ".join(text.casefold().split())


# A fixed bilingual vocabulary and direction grammar, usable before seeing any episodes.
DOMAIN = {"timer":r"таймер\w*", "audio":r"аудиосервис\w*", "weather":r"сервис\w* погоды|погод\w*"}
KIND = {
    "origin":r"восстановить происхождение|восстанавливают происхождение|просле\w*|откуда",
    "conditional":r"условие|проверка",
    "pass":r"переда\w*|заполня\w*",
    "transform":r"нормализ\w*|преобраз\w*|формируют|сформировать|выводят",
    "produce":r"вычисля\w*|получа\w*|получить|да[её]т",
}
ENTITY = {
    "device id":r"идентификатор\w* устройств\w*", "device name":r"им\w* устройств\w*",
    "device":r"устройств\w*", "endpoint":r"конечн\w* точк\w*", "state":r"состояни\w*",
    "city":r"названи\w* город\w*|город\w*", "place":r"карточк\w* места",
    "binding":r"привязк\w*", "started":r"момент\w* запуска", "deadline":r"срок\w*",
    "snapshot":r"снимок|снимк\w*", "longitude":r"долгот\w*", "latitude":r"широт\w*",
    "current":r"(?:раздел )?текущ\w* измерени\w*", "temperature":r"температур\w*",
    "forecast":r"прогноз\w*", "wind speed":r"скорост\w* ветр\w*", "result":r"итогов\w* сводк\w*",
    "event":r"событи\w*", "retry delay":r"задержк\w* повтора", "elapsed":r"прошедш\w* врем\w*",
    "raw":r"декодированн\w* текст\w*", "payload":r"объект\w* ответа", "number":r"числ\w*",
    "unknown":r"какое выражение|какое значение|какое исключение|что",
}


def mentions(q, vocabulary):
    found = [(m.start(),m.end(),label,m[0]) for label,pat in vocabulary.items()
             for m in re.finditer(r"\b(?:"+pat+r")\b",q,re.I)]
    return [m for m in sorted(found) if not any(a<=m[0] and b>=m[1] and b-a>m[1]-m[0]
                                                for a,b,_,_ in found)]


def fixed(q):
    domains = mentions(q,DOMAIN)
    kinds = mentions(q,KIND)
    nouns = mentions(q,ENTITY)
    if len({m[2] for m in domains}) != 1 or not kinds:
        return None
    # Prefer the more specific instruction to a generic computation in its premise.
    k = min(kinds,key=lambda m:list(KIND).index(m[2]))
    rel = k[2]
    entities = {}
    for start,_,label,word in nouns:
        prefix = q[:start].lower().split()
        prep = prefix[-1] if prefix else ""
        if label == "unknown":
            role = "target" if rel=="conditional" else "source"
        elif rel == "conditional" or prep in ("из","от","для") or rel=="pass" and prep!="в":
            role = "source"
        else:
            role = "target"
        entities.setdefault(role, set()).add((label,word))
    if any(len(entities.get(role,()))!=1 for role in ("source","target")):
        return None
    return dict(domain=list(domains[0][2:]),kind=list(k[2:]),
                **{role:list(next(iter(options))) for role,options in entities.items()})


@lru_cache(maxsize=16384)
def grams(text):
    text = " "+normalize(text)+" "
    return Counter(text[i:i+n] for n in (2,3) for i in range(len(text)-n+1))


def similarity(a,b):
    common = sum((a & b).values())
    return 2*common/(sum(a.values())+sum(b.values()))


class Memory:
    def __init__(self, examples):
        self.examples = examples
        self.exact = {normalize(row["q"]):row["hint"] for row in examples}
        df = Counter(g for row in examples for g in grams(row["q"]))
        self.idf = {g:1+log((1+len(examples))/(1+n)) for g,n in df.items()}
        self.vectors = [self.vector(row["q"]) for row in examples]

    def vector(self, q):
        v = {g:n*self.idf.get(g,1) for g,n in grams(q).items()}
        length = sqrt(sum(x*x for x in v.values()))
        return {g:x/length for g,x in v.items()}

    def nearest(self, q, threshold):
        vector = self.vector(q)
        ranking = [sum(x*vector.get(g,0) for g,x in v.items()) for v in self.vectors]
        best = max(ranking)
        if best < threshold:
            return None
        winners = [row["hint"] for row,v in zip(self.examples,ranking) if v==best]
        if any(any(h[k][0]!=winners[0][k][0] for k in FIELDS) for h in winners[1:]):
            return None
        result = {}
        for role,(label,old) in winners[0].items():
            _, candidates = spans(q,len(old.split())+1)
            aligned = sorted(((similarity(grams(old),grams(s.quote)),s.quote) for s in candidates),
                             key=lambda pair:-pair[0])
            if not aligned or aligned[0][0]<threshold:
                return None
            result[role] = [label,aligned[0][1]]
        return result


def either(q):
    return bool(re.search(r"\b(или|либо)\b",q,re.I))
