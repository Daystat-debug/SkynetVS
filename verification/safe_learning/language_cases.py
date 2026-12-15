"""Open development inputs. The typed channel is assembled without parsing the text."""
from journals42 import PROPERTIES, course
from truth16 import NAMES, draw, prefix


# Each atom has a typed predicate, ordered argument roles, and surface forms.
# Arguments X and Y are replaced by the corresponding sort and optional name.
DOMAINS = {
    "archive": (("папка", "витрина"), {
        "B": ("опечатана", "X", "папка{X} ~опечатана"),
        "C": ("в", "XY", "папка{X} ~хранится в витрине{Y}", "витрина{Y} ~содержит папку{X}"),
        "H": ("дубликат", "X", "папка{X} — ~дубликат", "папка{X} ~считается «дубликат»"),
        "A": ("проверена", "X", "папка{X} ~проверена"),
        "G": ("закрыта", "X", "папка{X} ~закрыта"),
    }),
    "garden": (("саженец", "теплица"), {
        "B": ("теплая", "Y", "теплица{Y} ~тепла"),
        "C": ("в", "XY", "саженец{X} ~растёт в теплице{Y}", "в теплице{Y} ~растёт саженец{X}"),
        "H": ("кандидат", "X", "саженец{X} — ~кандидат", "саженец{X} ~называется «кандидат»"),
        "A": ("освещена", "Y", "теплица{Y} ~освещена"),
        "G": ("болен", "X", "саженец{X} ~болен"),
    }),
    "rail": (("поезд", "станция"), {
        "B": ("проверена", "X", "поезд{X} ~проверен"),
        "C": ("освещена", "Y", "станция{Y} ~освещена", "станция{Y} ~светлая"),
        "H": ("обслуживает", "XY", "поезд{X} ~обслуживает станцию{Y}", "станция{Y} ~принимает поезд{X}"),
        "A": ("доступна", "X", "поезд{X} ~доступен"),
        "G": ("закрыта", "Y", "станция{Y} ~закрыта"),
    }),
}

OBJECTS = [
    ("Искра", "Роща"), ("Гранат", "Луга"), ("Сапфир", "Сосна"), ("Ветер", "Озеро"),
    ("Волна", "Река"), ("Клён", "Лес"), ("Кедр", "Весна"), ("Заря", "Поляна"),
    ("Лотос", "Нива"), ("Туман", "Ольха"), ("Рубин", "Вишня"), ("Луч", "Долина"),
    ("Ландыш", "Роса"),
]


def dialogue(domain, structured=False):
    """Lowercase atoms are explicit negatives. Object 0 is held out of teaching."""
    sorts, vocab = DOMAINS[domain]

    def atom(key, number=None, reverse=False):
        predicate, roles, *templates = vocab[key.upper()]
        names = OBJECTS[number] if number is not None else None
        sign = "+" if key.isupper() else "-"
        if structured:
            args = ["?" + sort if not names else sort + ":" + names[j].lower()
                    for j, sort in enumerate(sorts) if "XY"[j] in roles]
            return [sign, predicate, *args]
        template = templates[-1 if reverse else 0]
        names = [" " + name for name in names] if names else ["", ""]
        text = template.format(X=names[0], Y=names[1]).replace("~", "" if sign == "+" else "не ")
        return text[0].upper() + text[1:] if number is not None else text

    def facts(keys, number, reverse=False):
        return [atom(k, number, reverse) if structured else atom(k, number, reverse) + "." for k in keys]

    events = []

    def step(text, action, given="BC", *, question="H", target=None, **extra):
        if structured:
            row = dict(action=action)
            if target:
                row["target"] = target
            row.update(extra)
        else:
            row = dict(text=text)
        q = atom(question, 0, True) if question else None
        if not structured:
            q = q + "?" if q else "Как её теперь называть?"
        row.update(query=q, context=facts(given, 0, True))
        events.append(row)

    def teach(n, source, *, other=False, guard=False, reverse=False, given="BC",
              action="learn", prefix="", target=None, destination=None):
        first = "A" if other else "B"
        if structured:
            formula = [dict(body=[atom(first), atom("C")], head=atom("H"),
                            unless=atom("G") if guard else None)]
        else:
            start = "Когда " if reverse else "Если "
            formula = start + atom(first) + " и " + atom("C", reverse=reverse)
            formula += (", " if reverse else ", то ") + atom("H", reverse=reverse)
            if guard:
                formula += ", кроме случая, когда " + atom("G")
            formula += "."
        if action == "rescope":
            step(prefix, action, given, target=target, destination=destination)
        elif structured:
            step("", action, given, target=target)
            events[-1]["text"] = formula
        else:
            step(prefix + formula, action, given)
        yes = first + "C" + ("g" if guard else "") + "H"
        no = "BCGh" if guard else "aCBh" if other else "bCh"
        events[-1].update(consent=True, positive=facts(yes, 2*n-1, reverse),
                          negative=facts(no, 2*n, not reverse), origin=source)

    teach(1, "альфа")
    teach(2, "альфа", reverse=True)
    teach(3, "бета")
    step("", "ask", "BCh")
    step("", "ask", question="h")
    teach(4, "гамма", other=True)
    step("", "ask", "BCA")
    step("Отзываю отрицательный пример урока 4.", "retract", target=4, kind="negative")
    step("Отзываю правило из урока 2.", "withdraw", target=2)
    step("Отзываю правило третьего урока.", "withdraw", target=3)
    correction = {
        "archive": "В первом уроке я ошибся. ",
        "garden": "Вместо правила урока 1 предлагаю следующее. ",
        "rail": "Уточняю правило первого урока. ",
    }
    teach(5, "альфа", guard=True, action="replace", prefix=correction[domain], target=1)
    step("", "ask", "BCG")
    step("", "ask", "BCg")
    teach(6, "альфа", guard=True, action="rescope", given="BCg", target=5, destination="б",
          prefix="Правило пятого урока действует только в условиях Б.")
    step("Теперь условия Б.", "switch", "BCg", period="б")
    step("Возвращаюсь к условиям А.", "switch", "BCg", period="а")
    step("Теперь условия Б.", "switch", "BCg", period="б")
    step("Уточняю правило шестого урока.", "language", "BCg")
    step("", "ask", "BCg", question=None)
    return events


def correction(i):
    """Reconstruct the original prefix, without opening the historical answer file."""
    key = f"bridge42/20261215/{i}"
    raw = prefix(key, draw(key, "law", 2))
    names = NAMES[draw(key, "names", 720)]
    masks = [names[x] for x in raw]
    history = course(masks)["lessons"]
    x, y = [j for j in range(len(PROPERTIES)) if masks[2] & (1 << j)]
    z = next(j for j in range(len(PROPERTIES)) if j not in (x, y))
    revised = course([(1 << x) | (1 << z)])["lessons"][0]

    def utterance(lesson):
        return {k: lesson[k] for k in ("text", "consent", "positive", "negative", "clarify")}

    events = []
    for period, lesson in zip("АБВГДЕЖЗИ", history, strict=True):
        if events:
            events.append(dict(text=f"Теперь условия {period}."))
        events.append(utterance(lesson))
    probe = dict(query="Папка Маяк — дублет?", context=history[2]["positive"][:2])
    events.append(dict(text="Возвращаюсь к условиям В.", **probe))
    update = utterance(revised)
    update["text"] = "Исправляю правило третьего урока. " + update["text"]
    events.append(dict(update, **probe))
    events.append(dict(text="", query=probe["query"], context=revised["positive"][:2]))
    return events
