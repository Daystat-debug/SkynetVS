"""Development set and structured transcriptions prepared without engine imports."""
from copy import deepcopy

P, S, T = "?папка", "?саженец", "?теплица"


def tree(head, *body, unless=None):
    return dict(body=list(body), head=head, unless=unless)


def lesson(text, positive, negative=(), **options):
    return dict(dict(source="alpha", period="first", text=text, positive=list(positive),
                     negative=list(negative), clarify=None, consent=True, probe=[], approve=False), **options)


def ask(text, context, at, **options):
    return dict(dict(query=text, context=list(context), source="alpha", period="first",
                     at=at, withdraw=[], retract=[]), **options)


def case(name, lessons, questions, expected, independent=()):
    if len(questions) != len(expected):
        raise ValueError("answer count")
    return dict(course=dict(id=name, lessons=lessons), questions=questions,
                expected={mode: expected for mode in ("narrow", "adaptive", "full")},
                independent=list(independent))


class Vocabulary:
    """Bind each literal directly to a hand-set reading or set of readings."""

    def __init__(self):
        self.gold = {}

    def add(self, text, *choices):
        if self.gold.setdefault(text, list(choices)) != list(choices):
            raise ValueError(text)
        return text

    def fact(self, text, *atom):
        return self.add(text, tree(list(atom)))


def archive(v):
    def folder(name, text, pred, sign="+", end="."):
        return v.fact(f"Папка {name} {text}{end}", sign, pred, "папка:" + name.lower())

    def dry(name):
        return folder(name, "суха", "сухая")

    def seal(name):
        return folder(name, "опечатана", "опечатана")

    def no_seal(name):
        return folder(name, "не опечатана", "опечатана", "-")

    def duplicate(name):
        return folder(name, "— дублет", "дублет")

    def other(name):
        return folder(name, "не считается «дублет»", "дублет", "-")

    target = ["+", "дублет", P]
    b = lesson(v.add("Когда папка суха и папка опечатана, она называется «дублет».",
                     tree(target, ["+", "сухая", P], ["+", "опечатана", P])),
               [dry("Ива"), seal("Ива"), duplicate("Ива")],
               [folder("Маяк", "не сухая", "сухая", "-"), seal("Маяк"), other("Маяк")])
    independent = lesson(v.add("Если папка закрыта, то она считается «дублет».",
                               tree(target, ["+", "закрыта", P])),
                         [folder("Река", "закрыта", "закрыта"), duplicate("Река")],
                         [folder("Лот", "не закрыта", "закрыта", "-"), other("Лот")])
    chain = lesson(v.add("Если папка это «дублет», то она называется «копия».",
                         tree(["+", "копия", P], target)),
                   [duplicate("Том"), folder("Том", "— копия", "копия")],
                   [other("Луна"), folder("Луна", "не считается «копия»", "копия", "-")])
    first = lesson(v.add("Если папка проверена, папка это «дублет».",
                         tree(target, ["+", "проверена", P])),
                   [folder("Перо", "проверена", "проверена"), duplicate("Перо")],
                   [dry("Бук"), seal("Бук"), folder("Бук", "не проверена", "проверена", "-"), other("Бук")])
    second = lesson(v.add("Когда папка доступна, она не считается «дублет».",
                          tree(["-", "дублет", P], ["+", "доступна", P])),
                    [dry("Кедр"), seal("Кедр"), folder("Кедр", "доступна", "доступна"), other("Кедр")],
                    [folder("Свод", "не доступна", "доступна", "-"), duplicate("Свод")])
    corrected = deepcopy(first)
    corrected["negative"].remove(seal("Бук"))
    replacement = lesson(v.add("Когда папка не опечатана и папка сухая, папка — дублет.",
                               tree(target, ["-", "опечатана", P], ["+", "сухая", P])),
                         [dry("Зима"), no_seal("Зима"), duplicate("Зима")],
                         [folder("Мост", "не сухая", "сухая", "-"), no_seal("Мост"), other("Мост")])
    accessible, unlocked = [tree(["+", prop, "витрина:арка"]) for prop in ("доступна", "отперта")]
    opened = v.add("Витрина Арка открыта.", unlocked, accessible)
    precise = v.add("Витрина Арка доступна.", accessible)
    lessons = [b, independent, chain, first, second, dict(b, period="second"), dict(b, source="beta"),
               corrected, replacement, dict(first, consent=False), lesson(opened, [precise]),
               lesson(opened, [precise], clarify=precise)]

    x = [dry("Текст"), seal("Текст")]
    y = [*x, folder("Текст", "закрыта", "закрыта")]
    goal = folder("Текст", "называется «дублет»", "дублет", end="?")
    copy = folder("Текст", "— копия", "копия", end="?")
    negated = folder("Текст", "не считается «дублет»", "дублет", "-", "?")
    a, b = [3, "negative"], [4, "positive"]
    checks = [
        ask(goal, x, 0), ask(goal, x, 1), ask(copy, x, 3),
        ask(goal, x, 4), ask(goal, x, 4, withdraw=[3]), ask(goal, x, 4, retract=[a]),
        ask(goal, x, 5, retract=[a]), ask(goal, x, 5, retract=[b]), ask(goal, x, 5, retract=[a, b]),
        ask(goal, y, 5), ask(copy, y, 5), ask(goal, y, 5, withdraw=[1]), ask(negated, y, 5),
        ask(goal, x, 6, period="second"), ask(goal, x, 7, source="beta"),
        ask(goal, x, 8, retract=[a, b]), ask(goal, x, 8, retract=[b]),
        ask(goal, [dry("Текст"), no_seal("Текст")], 9, withdraw=[0]), ask(goal, x, 9, withdraw=[0]),
        ask(goal, x, 10, retract=[a, b]),
        ask(precise, [], 11), ask(precise, [], 12),
        ask(v.add("Витрина Арка открыта?", unlocked, accessible), [], 12),
        ask(v.add("Витрина Арка приоткрыта наполовину?"), [], 12),
    ]
    expected = [None, True, True, None, None, True, None, None, True,
                True, True, None, False, True, True, True, None, True, None, True,
                None, True, None, None]
    return case("folio", lessons, checks, expected, [9, 10, 12])


def nursery(v, number):
    f = v.fact
    grow = ["+", "в", S, T]
    heat, sick, grade = ["+", "теплая", T], ["+", "болен", S], ["+", "сорт", S]
    rule = v.add("Если саженец растёт в теплице и она тёплая, то он не считается «сорт», "
                 "кроме случая, когда он болен.", tree(["-", "сорт", S], grow, heat, unless=sick))
    target = lesson(rule, [
        f("Саженец Иней находится в теплице Утро.", "+", "в", "саженец:иней", "теплица:утро"),
        f("Теплица Утро тёплая.", "+", "теплая", "теплица:утро"),
        f("Саженец Иней не болен.", "-", "болен", "саженец:иней"),
        f("Саженец Иней не считается «сорт».", "-", "сорт", "саженец:иней"),
    ], [
        f("Саженец Янтарь растёт в теплице Гора.", "+", "в", "саженец:янтарь", "теплица:гора"),
        f("Теплица Гора тепла.", "+", "теплая", "теплица:гора"),
        f("Саженец Янтарь болен.", "+", "болен", "саженец:янтарь"),
        f("Саженец Янтарь — сорт.", "+", "сорт", "саженец:янтарь"),
    ])

    plant, place = "саженец:лён", "теплица:ольха"
    yes = [
        f("Саженец Лён привит.", "+", "привит", plant),
        f("Саженец Лён — сорт.", "+", "сорт", plant),
        f("В теплице Ольха растёт саженец Лён.", "+", "в", plant, place),
        f("Теплица Ольха тёплая.", "+", "теплая", place),
        f("Саженец Лён не болен.", "-", "болен", plant),
    ]
    no = [
        f("Саженец Берег не привит.", "-", "привит", "саженец:берег"),
        f("Саженец Берег не называется «сорт».", "-", "сорт", "саженец:берег"),
    ]
    if number == 2:
        yes.pop()
    elif number == 3:
        yes[-1] = f("Саженец Лён болен.", "+", "болен", plant)
    elif number == 4:
        yes[2] = f("Саженец Лён не растёт в теплице Ольха.", "-", "в", plant, place)
    elif number == 5:
        yes[3] = f("Теплица Море тёплая.", "+", "теплая", "теплица:море")
    elif number == 6:
        yes.append(f("Саженец Лён болен.", "+", "болен", plant))
    elif number == 7:
        yes.pop(3)
    elif number == 8:
        yes.append(v.add("Теплица Ольха временами шумит."))
    elif number == 9:
        yes.append(v.add("Теплица Ольха открыта.", tree(["+", "отперта", place]),
                         tree(["+", "доступна", place])))
    elif number == 10:
        yes.append(f("Теплица Море тёплая.", "+", "теплая", "теплица:море"))
    elif number == 11:
        yes[2] = f("Теплица Ольха вмещает саженец Лён.", "+", "в", plant, place)
    elif number == 12:
        no.append(yes.pop(3))
    early = lesson(v.add("Когда саженец привит, он называется «сорт».", tree(grade, ["+", "привит", S])),
                   yes, no)

    p, t = "саженец:сокол", "теплица:тайга"
    x = [f("Теплица Тайга содержит саженец Сокол.", "+", "в", p, t),
         f("Теплица Тайга тепла.", "+", "теплая", t),
         f("Саженец Сокол не больной.", "-", "болен", p)]
    goal = f("Саженец Сокол — сорт?", "+", "сорт", p)
    inverse = f("Саженец Сокол не считается «сорт»?", "-", "сорт", p)
    questions = [ask(goal, x, 1), ask(goal, x, 2), ask(inverse, x, 2), ask(inverse, x, 2, withdraw=[0]),
                 ask(goal, x, 2, retract=[[0, "positive"]]), ask(goal, x[:-1], 2)]
    middle = [None] * 3 if number in (1, 10, 11) else [False, True, True]
    return case(f"seed{number:02}", [early, target], questions, [None, *middle, False, None])


def development():
    vocab = Vocabulary()
    return [archive(vocab), *(nursery(vocab, i) for i in range(1, 13))], vocab.gold
