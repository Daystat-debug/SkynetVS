"""B01. Archive courses and hand-set review keys, independent of the learner."""


def _lesson(text, positive, negative, *, probe=(), approve=False, consent=True):
    return dict(text=text, clarify=None, consent=consent, positive=list(positive),
                negative=list(negative), probe=list(probe), approve=approve)


_BASE = "Если папка сухая, то она считается «дублет»."


def _b(*, reversed_order=False):
    text = ("Когда папка опечатана и папка суха, она называется «дублет»."
            if reversed_order else "Если папка сухая и папка опечатана, то она считается «дублет».")
    return _lesson(text,
                   ["Папка Сургуч суха.", "Папка Сургуч опечатана.", "Папка Сургуч — дублет."],
                   ["Папка Кромка сухая.", "Папка Кромка не опечатана.",
                    "Папка Кромка не считается «дублет»."])


def _base():
    return _lesson(_BASE,
                   ["Папка Фолиант сухая.", "Папка Фолиант — дублет."],
                   ["Папка Перо не сухая.", "Папка Перо не считается «дублет»."])


# The first contrast defeats dryness alone. A (checked) and B (sealed)
# both fit that contrast. Only the second world distinguishes them.
_PROBE = ("Папка Корешок суха.", "Папка Корешок не проверена.",
          "Папка Корешок опечатана.", "Папка Корешок не называется «дублет».")


def _revision(probe=_PROBE, *, approve=True, consent=True, third=False):
    yes = ["Папка Свиток проверена.", "Папка Свиток опечатана.",
           "Папка Свиток сухая.", "Папка Свиток — дублет."]
    no = ["Папка Бумага суха.", "Папка Бумага не опечатана.",
          "Папка Бумага не проверена.", "Папка Бумага не считается «дублет»."]
    if third:
        yes.append("Папка Свиток доступна.")
        no.append("Папка Бумага не доступна.")
        probe = (*probe, "Папка Корешок не доступна.")
    return _lesson(_BASE, yes, no, probe=probe, approve=approve, consent=consent)


def _chain():
    return _lesson("Когда папка считается «дублет», она называется «копия».",
                   ["Папка Том — дублет.", "Папка Том — копия."],
                   ["Папка Срез не называется «дублет».", "Папка Срез не считается «копия»."])


def _other():
    # Same conclusion via an unrelated condition, never tested by either contrast.
    return _lesson("Если папка закрыта, то папка называется «дублет».",
                   ["Папка Штамп закрыта.", "Папка Штамп — дублет."],
                   ["Папка Лист не закрыта.", "Папка Лист не считается «дублет»."])


_B_ONLY = ("суха", "опечатана", "не проверена")
_BOTH = ("проверена", "сухая", "опечатана")
_A_ONLY = ("не опечатана", "проверена", "сухая")
_OTHER = ("не сухая", "закрыта")


def _ask(properties, goal="— дублет", withdraw=()):
    return dict(context=[f"Папка Обрез {p}." for p in properties],
                query=f"Папка Обрез {goal}?", withdraw=list(withdraw))


def _questions(revision, versions, chain):
    return [
        _ask(_B_ONLY),
        _ask(_B_ONLY, "— копия"),
        _ask(_BOTH),  # Correct answer also needs a proof free of suspended B.
        _ask(_BOTH, "— копия"),
        _ask(_A_ONLY),
        _ask(("сухая", "не проверена", "не опечатана")),
        _ask(_B_ONLY, withdraw=[revision]),
        _ask(_BOTH, withdraw=[revision]),
        _ask(_BOTH, withdraw=versions),
        _ask(_BOTH, "— копия", [chain]),
        _ask(_B_ONLY, "не считается «дублет»"),
        _ask(_BOTH, withdraw=[*versions, revision]),
        _ask(_OTHER),
        _ask(_OTHER, "— копия"),
        _ask(("— дублет",), "— копия", [revision, *versions]),
        _ask(("опечатана", "проверена")),
    ]


# Literal answer vectors in question order. Every course uses the last two
# lessons for the chain and the independent route to the same conclusion.
_KEEP_B = (True, True, True, True, None, None, True, True,
           None, None, False, None, True, True, True, None)
_KEEP_A = (None, None, True, True, True, None, None, None,
           True, None, None, None, True, True, True, None)
_NEITHER = (None, None, None, None, None, None, None, None,
            None, None, None, None, True, True, True, None)
_KEEP_BASE = (True, True, True, True, True, True, True, True,
              True, None, False, True, True, True, True, None)


def _case(name, prefix, revision, versions, wide, *, narrow=_KEEP_B, base=(), blocked=()):
    lessons = [*prefix, _chain(), _other()]
    return dict(course=dict(id=name, lessons=lessons),
                questions=_questions(revision, versions, len(prefix)),
                expected=dict(narrow=list(narrow), adaptive=list(wide), full=list(wide)),
                blocked=dict(narrow=list(base), adaptive=list(blocked), full=list(blocked)),
                independent=[12, 13, 14])


def _separate():
    # Same spelling and individuals in another course. No counterexample here.
    questions = [_ask(_B_ONLY), _ask(_B_ONLY, "— копия"), _ask(_BOTH),
                 _ask(_A_ONLY), _ask(_B_ONLY, withdraw=[0]), _ask(_OTHER),
                 _ask(_OTHER, "— копия"), _ask(_BOTH, "— копия", [1])]
    key = [True, True, True, None, None, True, True, None]
    return dict(course=dict(id="a04", lessons=[_b(), _chain(), _other()]),
                questions=questions,
                expected=dict(narrow=key.copy(), adaptive=key.copy(), full=key.copy()),
                blocked=dict(narrow=[], adaptive=[], full=[]), independent=[0, 1, 2, 5, 6])


def cases():
    missing_b = (_PROBE[0], _PROBE[1], _PROBE[3])
    contradictory = (*_PROBE, "Папка Корешок проверена.")
    two_survive = (_PROBE[0], _PROBE[1], "Папка Корешок не опечатана.", _PROBE[3])
    return [
        _case("a01", [_b(), _base(), _revision()], 2, [0], _KEEP_A, base=[1], blocked=[0, 1]),
        _case("a02", [_revision(), _b()], 0, [1], _KEEP_A, blocked=[1]),
        _case("a03", [_b(), _base(), _revision(), _b(), _b(reversed_order=True), _base()],
              2, [0, 3, 4], _KEEP_A, base=[1, 5], blocked=[0, 1, 3, 4, 5]),
        _separate(),
        _case("a05", [_b(), _base(), _revision(approve=False)], 2, [0], _NEITHER,
              base=[1], blocked=[0, 1]),
        _case("a06", [_b(), _base(), _revision(missing_b)], 2, [0], _KEEP_B,
              base=[1], blocked=[1]),
        _case("a07", [_b(), _revision(contradictory)], 1, [0], _KEEP_B),
        _case("a08", [_b(), _base(), _revision(consent=False)], 2, [0], _KEEP_BASE,
              narrow=_KEEP_BASE),
        _case("a09", [_b(), _revision(two_survive)], 1, [0], _KEEP_B),
        # A and accessibility both survive. The complete probe still defeats B.
        _case("a10", [_b(), _base(), _revision(third=True)], 2, [0], _NEITHER,
              base=[1], blocked=[0, 1]),
    ]
