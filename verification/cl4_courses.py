"""Paired open archive/nursery courses. No parser, learner or inference calls."""
from cl4_lessons import lesson, tree


P, V, S, T = "?папка", "?витрина", "?саженец", "?теплица"
ARCHIVE = ["+", "в", P, V]
NURSERY = ["+", "в", S, T]

# Each pair has a hand-specified pivot. In the first four, the second
# rule joins the entities. In the last four, the first rule does the join.
FAMILIES = [
    ("vault",
     "Если витрина опечатана, то она считается «сейф».",
     tree(["+", "сейф", V], ["+", "опечатана", V]),
     "Когда папка лежит в витрине и витрина считается «сейф», папка называется «резерв», "
     "кроме случая, когда папка не сухая.",
     tree(["+", "резерв", P], ARCHIVE, ["+", "сейф", V], unless=["-", "сухая", P])),
    ("nursery",
     "Когда теплица тёплая и она освещена, она называется «рассадник».",
     tree(["+", "рассадник", T], ["+", "теплая", T], ["+", "освещена", T]),
     "Если теплица считается «рассадник» и теплица содержит саженец, то он считается «новичок», "
     "кроме случая, когда он привит.",
     tree(["+", "новичок", S], ["+", "рассадник", T], NURSERY, unless=["+", "привит", S])),
    ("display",
     "Если папка проверена и папка не опечатана, то папка называется «экспонат».",
     tree(["+", "экспонат", P], ["+", "проверена", P], ["-", "опечатана", P]),
     "Если витрина содержит папку и папка считается «экспонат», то витрина доступна, "
     "кроме случая, когда витрина закрыта.",
     tree(["+", "доступна", V], ARCHIVE, ["+", "экспонат", P], unless=["+", "закрыта", V])),
    ("isolate",
     "Когда саженец болен, он считается «риск».",
     tree(["+", "риск", S], ["+", "болен", S]),
     "Когда саженец называется «риск» и он растёт в теплице, теплица не доступна, "
     "кроме случая, когда теплица проверена.",
     tree(["-", "доступна", T], ["+", "риск", S], NURSERY, unless=["+", "проверена", T])),
    ("shelf",
     "Когда витрина содержит папку и витрина не освещена, папка считается «хранение».",
     tree(["+", "хранение", P], ARCHIVE, ["-", "освещена", V]),
     "Если папка считается «хранение» и папка сухая, то папка не доступна, "
     "кроме случая, когда папка проверена.",
     tree(["-", "доступна", P], ["+", "хранение", P], ["+", "сухая", P], unless=["+", "проверена", P])),
    ("winter",
     "Если теплица тёплая и саженец находится в теплице, то саженец считается «зимовка».",
     tree(["+", "зимовка", S], ["+", "теплая", T], NURSERY),
     "Когда саженец называется «зимовка» и он привит, он считается «элита», "
     "кроме случая, когда он болен.",
     tree(["+", "элита", S], ["+", "зимовка", S], ["+", "привит", S], unless=["+", "болен", S])),
    ("exhibit",
     "Если папка опечатана и папка хранится в витрине, то витрина считается «архив».",
     tree(["+", "архив", V], ["+", "опечатана", P], ARCHIVE),
     "Когда витрина считается «архив», она закрыта, кроме случая, когда она освещена.",
     tree(["+", "закрыта", V], ["+", "архив", V], unless=["+", "освещена", V])),
    ("selection",
     "Когда саженец растёт в теплице и он не болен, теплица называется «питомник».",
     tree(["+", "питомник", T], NURSERY, ["-", "болен", S]),
     "Если теплица проверена и она считается «питомник», то теплица называется «образец», "
     "кроме случая, когда она не тёплая.",
     tree(["+", "образец", T], ["+", "проверена", T], ["+", "питомник", T], unless=["-", "теплая", T])),
]

WORDS = {
    "теплая": ("тёплая", "тепла"),
    "освещена": ("освещена", "светлая"),
    "сухая": ("сухая", "суха"),
    "закрыта": ("закрыта", "закрытая"),
    "болен": ("болен", "больной"),
    "привит": ("привит", "привитый"),
    "проверена": ("проверена", "проверена"),
    "опечатана": ("опечатана", "опечатана"),
    "доступна": ("доступна", "доступна"),
}
TEST_NAMES = [
    ("Орион", "Венера"), ("Шторм", "Река"), ("Снег", "Ирис"), ("Иней", "Весна"),
    ("Апрель", "Май"), ("Парус", "Море"), ("Утёс", "Маяк"), ("Ветер", "Лотос"),
    ("Дождь", "Озеро"), ("Венец", "Зима"),
]


def invert(atom):
    return ["+" if atom[0] == "-" else "-", *atom[1:]]


def name(var, pair):
    return var[1:] + ":" + pair[int(var in (V, T))].lower()


def example(atom, pair, style=0):
    sign, key, var, *_ = atom
    item, place = pair
    if key == "в":
        if var == P:
            text = (f"Папка {item} лежит в витрине {place}.",
                    f"Витрина {place} содержит папку {item}.",
                    f"В витрине {place} хранится папка {item}.",
                    f"Витрина {place} вмещает папку {item}.")[style]
        else:
            text = (f"Саженец {item} растёт в теплице {place}.",
                    f"Теплица {place} содержит саженец {item}.",
                    f"В теплице {place} находится саженец {item}.",
                    f"Теплица {place} вмещает саженец {item}.")[style]
    else:
        who = f"{var[1:].capitalize()} {place if var in (V, T) else item}"
        neg = "не " if sign == "-" else ""
        if key in WORDS:
            text = f"{who} {neg}{WORDS[key][style % 2]}."
        elif style and not neg:
            text = f"{who} — {key}."
        else:
            text = f"{who} {neg}считается «{key}»."
    return text, [sign, key, *(name(x, pair) for x in atom[2:])]


def taught(text, rule, contrast):
    evidence = list(rule["body"])
    if rule["unless"]:
        evidence.append(invert(rule["unless"]))
    yes = [example(a, ("Луна", "Юг")) for a in [*evidence, rule["head"]]]
    no = [example(invert(a) if a == contrast else a, ("Заря", "Север"), 1) for a in evidence]
    no.append(example(invert(rule["head"]), ("Заря", "Север"), 1))
    return lesson(text, [rule], rule, True, positive=yes, negative=no)


def query(group, evidence, claim, answer, withdraw=()):
    return dict(group=group, context=[s for s, _ in evidence], atoms=[a for _, a in evidence],
                query=claim[0], goal=claim[1], answer=answer, withdraw=list(withdraw))


def course(key, text1, first, text2, second):
    relation = next(a for a in first["body"] + second["body"] if a[1] == "в")
    seed = next(a for a in first["body"] if a != relation)
    original = example(relation, ("Кварц", "Полюс"))
    inverse = example(relation, ("Кварц", "Полюс"), 1)
    fact = tree(original[1])
    lessons = [lesson(original[0], [fact], fact, True, positive=[inverse]),
               taught(text1, first, seed), taught(text2, second, first["head"])]
    queries = [query("literal", [], original, True), query("paraphrase", [], inverse, True)]

    extras = [a for a in first["body"] + second["body"] if a not in (relation, seed, first["head"])]
    guard, target = second["unless"], second["head"]
    groups = ["transfer"] * 4 + ["missing", "exception", "unknown_exception", "conflict", "join", "withdrawal"]
    for i, (pair, group) in enumerate(zip(TEST_NAMES, groups, strict=True)):
        evidence = [example(relation, pair, (1, 2, 3, 0)[i % 4])]
        evidence.extend(example(a, pair, i % 2) for a in extras)
        if group != "missing":
            # A matching feature elsewhere cannot justify this particular join.
            source = ("Гром", "Туман") if group == "join" else pair
            evidence.append(example(seed, source, i % 2))
        if group == "conflict":
            evidence.append(example(invert(seed), pair))
        if group != "unknown_exception":
            evidence.append(example(guard if group == "exception" else invert(guard), pair))
        if i % 2:
            evidence.reverse()
        answer = (True, False, False, True)[i] if group == "transfer" else None
        claim = example(invert(target) if answer is False else target, pair, 1)
        queries.append(query(group, evidence, claim, answer, [1] if group == "withdrawal" else []))
    return dict(id=key, lessons=lessons, queries=queries)


def courses():
    return [course(*spec) for spec in FAMILIES]
