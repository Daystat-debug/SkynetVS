"""Railway family. The author of the exhaustive check supplies literal readings."""
from copy import deepcopy


def build():
    labels = {}

    def record(text, head, body=None, unless=None):
        value = [dict(head=head, body=body or [], unless=unless)] if head else []
        assert labels.setdefault(text, value) == value
        return text

    def train(name, prop, key, sign="+", end="."):
        return record(f"Поезд {name} {prop}{end}", [sign, key, "поезд:" + name.lower()])

    def light(stop, word="освещена"):
        return record(f"Станция {stop} {word}.", ["+", "освещена", "станция:" + stop.lower()])

    def route(name, stop, reverse=False, sign="+"):
        neg = "" if sign == "+" else "не "
        text = (f"Станция {stop} {neg}принимает поезд {name}." if reverse
                else f"Поезд {name} {neg}обслуживает станцию {stop}.")
        return record(text, [sign, "обслуживает", "поезд:" + name.lower(), "станция:" + stop.lower()])

    def lesson(text, yes, no, consent=True):
        return dict(text=text, clarify=None, consent=consent, positive=yes, negative=no,
                    probe=[], approve=False, source="timetable", period="spring")

    def express(name, yes):
        return train(name, "— экспресс" if yes else "не считается «экспресс»",
                     "экспресс", "+" if yes else "-")

    def unchecked(name):
        return train(name, "не проверен", "проверена", "-")

    def example(name, stop, reverse=False):
        return [route(name, stop, reverse), light(stop), unchecked(name)]

    head = ["+", "экспресс", "?поезд"]
    guard = ["+", "проверена", "?поезд"]
    body = [["+", "обслуживает", "?поезд", "?станция"], ["+", "освещена", "?станция"]]
    clause = record("Если поезд обслуживает станцию и станция освещена, то он считается "
                    "«экспресс», кроме случая, когда поезд проверен.", head, body, guard)
    base = lesson(clause, [*example("Север", "Вятка", True), express("Север", True)],
                  [route("Сад", "Тула"), light("Тула", "светлая"),
                   train("Сад", "проверен", "проверена"), express("Сад", False)])

    def counter(name, stop):
        text = record("Когда поезд доступен, он называется «экспресс».", head,
                      [["+", "доступна", "?поезд"]])
        return lesson(text, [train("Луч", "доступен", "доступна"), express("Луч", True)],
                      [train(name, "не доступен", "доступна", "-"), *example(name, stop, True),
                       express(name, False)])

    def family(early):
        first, second = counter("Клин", "Дно"), counter("Маяк", "Тында")
        refused = lesson(clause, [], [], False)
        other = lesson(record("Если поезд закрыт, то поезд называется «экспресс».", head,
                              [["+", "закрыта", "?поезд"]]),
                       [train("Ветер", "закрыт", "закрыта"), express("Ветер", True)],
                       [train("Гром", "не закрыт", "закрыта", "-"), express("Гром", False)])
        chain = lesson(record("Когда поезд называется «экспресс», он считается «скорый».",
                              ["+", "скорый", "?поезд"], [head]),
                       [express("Лес", True), train("Лес", "— скорый", "скорый")],
                       [express("Степь", False), train("Степь", "не называется «скорый»", "скорый", "-")])
        lessons = [first, base] if early else [base, first]
        lessons.extend([second, other, chain, refused, dict(base, period="winter"),
                        dict(base, source="extra")])
        questions, key = [], []
        i, j = int(early), int(not early)
        one, two = [j, "negative"], [2, "negative"]
        both = [one, two]
        normal = example("Лотос", "Роса", not early)
        extra = normal + [train("Лотос", "закрыт", "закрыта")]
        target = train("Лотос", "— экспресс", "экспресс", end="?")
        later = train("Лотос", "считается «скорый»", "скорый", end="?")

        def ask(answer, context=normal, query=target, at=len(lessons), **changes):
            questions.append(dict(dict(at=at, source="timetable", period="spring",
                                       context=context, query=query, withdraw=[], retract=[]), **changes))
            key.append(answer)

        ask(None, at=0)
        ask(None if early else True, at=1)
        ask(None, at=2)
        ask(True, at=2, retract=[one])
        ask(None, at=3, retract=[one])
        ask(None, retract=[two])
        ask(True, retract=both)
        ask(None, withdraw=[j, 2])
        ask(True, extra)
        ask(True, extra, later)
        ask(True, extra, later, withdraw=[i])
        ask(None, extra, later, withdraw=[3])
        ask(True, normal, later, retract=both)
        ask(None, normal, later, retract=both, withdraw=[4])
        ask(None, retract=both, withdraw=[i])
        ask(False, extra, train("Лотос", "не считается «экспресс»", "экспресс", "-", "?"))
        ask(True, period="winter")
        ask(True, source="extra")
        ask(None, period="winter", at=6)
        ask(None, normal[:2], retract=both)
        ask(None, [normal[0], light("Луга"), normal[2]], retract=both)
        ask(None, [route("Лотос", "Роса", False, "-"), *normal[1:]], retract=both)
        ask(None, extra + [record("Станция Роса многопутна.", None)])
        ask(None, extra + [express("Лотос", False)], later)
        ask(None, extra + [express("Лотос", False)])
        ask(True, extra, later, retract=both, withdraw=[3])
        return dict(course=dict(id="railBack" if early else "railFront", lessons=lessons),
                    questions=questions, independent=[8, 9, 10, 15, 25],
                    expected={k: key[:] for k in ("narrow", "adaptive", "full")})

    return deepcopy([family(False), family(True)]), labels


def cases():
    return build()[0]


def gold():
    return build()[1]
