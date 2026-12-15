"""Bounded Russian clause grammar. No lesson bank, query answers or ranking."""
from itertools import product
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cognitive_language import lexical, serve
from cognitive_core import candidate, cite, digest, rule

# case forms in subject, object and locative positions
NOUNS = {
    "папка": ("папка", "папку", "папке"),
    "витрина": ("витрина", "витрину", "витрине"),
    "саженец": ("саженец", "саженец", "саженце"),
    "теплица": ("теплица", "теплицу", "теплице"),
}
GENDER = {k: "он" if k == "саженец" else "она" for k in NOUNS}
PROPS = {
    "сухая": ("сухая", "сухой", "суха", "сух"),
    "закрыта": ("закрыта", "закрыт", "закрытая", "закрытый"),
    "теплая": ("теплая", "теплый", "тепла", "тепел"),
    "болен": ("болен", "больна", "больной", "больная"),
    "привит": ("привит", "привита", "привитый", "привитая"),
    "опечатана": ("опечатана", "опечатан"),
    "отперта": ("отперта", "отперт", "открыта", "открыт"),
    "доступна": ("доступна", "доступен", "открыта", "открыт"),
    "освещена": ("освещена", "освещен", "светлая", "светлый"),
    "проверена": ("проверена", "проверен"),
}
LOC = {"находится", "лежит", "хранится", "растет", "стоит"}
CONTAINS = {"содержит", "вмещает"}


def original(text, token):
    return text[token[1]:token[2]].lower()


def consume(seq, *words):
    if [t[0] for t in seq[:len(words)]] == list(words):
        del seq[:len(words)]
        return True
    return False


def noun(text, seq, case, variables, seen):
    if not seq:
        return []
    word = seq.pop(0)[0]
    if case == 0 and variables and word in ("он", "она"):
        return sorted(x for x in seen if GENDER[x[1:]] == word)
    for kind, forms in NOUNS.items():
        if word == forms[case]:
            if variables:
                return ["?" + kind]
            if seq and re.fullmatch("[а-яё]{1,28}", seq[0][0]) and text[seq[0][1]].isupper():
                return [kind + ":" + original(text, seq.pop(0))]
    return []


def verb(seq, choices):
    sign = "-" if consume(seq, "не") else "+"
    if seq and seq[0][0] in choices:
        seq.pop(0)
        return sign


def clause(text, tokens, variables, seen):
    seq = tokens.copy()
    if consume(seq, "в"):
        places = noun(text, seq, 2, variables, seen)
        sign = verb(seq, LOC)
        things = noun(text, seq, 0, variables, seen)
        return [[sign, "в", a, b] for a, b in product(things, places) if sign and not seq]
    subjects = noun(text, seq, 0, variables, seen)
    sign = "-" if consume(seq, "не") else "+"
    if not subjects or not seq:
        return []
    first = seq[0][0]
    if first in LOC | CONTAINS:
        seq.pop(0)
        if first in LOC and not consume(seq, "в"):
            return []
        objects = noun(text, seq, 2 if first in LOC else 1, variables, seen)
        pairs = product(subjects, objects) if first in LOC else product(objects, subjects)
        return [[sign, "в", a, b] for a, b in pairs if not seq]
    if first in ("это", "считается", "называется", "—"):
        seq.pop(0)
        if sign == "+" and consume(seq, "не"):
            sign = "-"
        if len(seq) == 3 and seq[0][0] == "«" and seq[-1][0] == "»":
            seq = seq[1:2]
        if len(seq) != 1 or not re.fullmatch("[а-я]{2,28}", seq[0][0]):
            return []
        label = original(text, seq[0])
        if label in {w for forms in PROPS.values() for w in forms}:
            return []
        return [[sign, label, s] for s in subjects]
    if len(seq) != 1:
        return []
    return [[sign, key, s] for key, forms in PROPS.items() if first in forms for s in subjects]


def split(seq, word):
    groups = [[]]
    for token in seq:
        if token[0] == word:
            groups.append([])
        else:
            groups[-1].append(token)
    return groups


def parts(text):
    if type(text) is not str or len(text) > 400 or not text.isprintable():
        return
    seq = lexical.tokens(text)
    if seq and seq[-1][0] == ".":
        seq.pop()
    if not seq:
        return
    if seq[0][0] not in ("если", "когда"):
        yield [], seq, []
        return
    chunks = split(seq[1:], ",")
    if len(chunks) not in (2, 4):
        return
    body, head = chunks[:2]
    consume(head, "то")
    guard = []
    if len(chunks) == 4:
        guard = chunks[3]
        if lexical.words(chunks[2]) != "кроме случая" or not consume(guard, "когда") or not guard:
            return
    conditions = split(body, "и")
    if 1 <= len(conditions) <= 4 and all(conditions) and head:
        yield conditions, head, guard


def typed(path):
    kinds = {v.lstrip("?").split(":")[0] for atom in path for v in atom[2:]}
    domains = (("папка", "витрина"), ("саженец", "теплица"))
    for domain in domains:
        if kinds <= set(domain):
            return all(a[1] != "в" or tuple(v.lstrip("?").split(":")[0] for v in a[2:]) == domain
                       for a in path)
    return False


def readings(text):
    found = {}
    for body, head, guard in parts(text):
        groups = [*body, head] + ([guard] if guard else [])
        paths = [[]]
        for i, group in enumerate(groups):
            more = []
            for path in paths:
                seen = {v for atom in path for v in atom[2:]}
                for atom in clause(text, group, bool(body), seen):
                    if body and i >= len(body) and not set(atom[2:]) <= seen:
                        continue
                    more.append(path + [atom])
            if len(more) > 32:
                return []
            paths = more
        for path in paths:
            if not typed(path):
                continue
            tree = dict(body=path[:len(body)], head=path[len(body)], unless=path[-1] if guard else None)
            grounds = [cite(text, g[0][1], g[-1][2], "clause") for g in groups]
            grounds.append(rule("conditional" if body else "assertion"))
            found[digest(tree)] = candidate(tree, text, grounds)
    return list(found.values())


if __name__ == "__main__":
    serve(readings)
