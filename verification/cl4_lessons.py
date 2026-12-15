"""Open CL4 lessons. Russian turns and hand-labelled structures, without parser imports."""


def tree(head, *body, unless=None):
    return dict(body=list(body), head=head, unless=unless)


def lesson(text, readings, chosen, usable, *, positive=(), negative=(),
           clarify=None, consent=True):
    """Keep the text, structured input and adjudication in separate projections."""
    origin = dict(text=text, clarify=clarify and clarify[0], consent=consent,
                  positive=[s for s, _ in positive], negative=[s for s, _ in negative])
    oracle = dict(text=readings, clarify=clarify and clarify[1], consent=consent,
                  positive=[a for _, a in positive], negative=[a for _, a in negative])
    expected = dict(tree=chosen, saved=chosen is not None and consent, usable=usable)
    return dict(input=origin, structured=oracle, expected=expected)


def cases():
    # Each row starts a fresh episode. Repeated inputs isolate a change in evidence.
    p, v, s, t = "?папка", "?витрина", "?саженец", "?теплица"
    a, b = "папка:луна", "папка:заря"
    x, y = "витрина:юг", "витрина:север"
    c, d = "саженец:лён", "саженец:клён"
    u, w = "теплица:искра", "теплица:вега"
    dry = ("Папка Луна суха.", ["+", "сухая", a])
    damp = ("Папка Луна не сухая.", ["-", "сухая", a])
    damp_b = ("Папка Заря не сухая.", ["-", "сухая", b])
    placed = ("В витрине Юг лежит папка Луна.", ["+", "в", a, x])
    placed_b = ("Витрина Север содержит папку Заря.", ["+", "в", b, y])
    sealed = ("Витрина Юг опечатана.", ["+", "опечатана", x])
    unsealed = ("Витрина Север не опечатана.", ["-", "опечатана", y])
    accessible = ("Витрина Юг доступна.", ["+", "доступна", x])
    healthy = ("Саженец Лён не болен.", ["-", "болен", c])
    sick = ("Саженец Клён болен.", ["+", "болен", d])
    graft = ("Саженец Лён привитый.", ["+", "привит", c])
    ungrafted = ("Саженец Клён не привит.", ["-", "привит", d])
    planted = ("Теплица Искра содержит саженец Лён.", ["+", "в", c, u])
    planted_d = ("Саженец Клён находится в теплице Вега.", ["+", "в", d, w])
    warm = ("Теплица Искра тепла.", ["+", "теплая", u])
    cold = ("Теплица Вега не тёплая.", ["-", "теплая", w])

    opened = [tree(["+", "отперта", x]), tree(["+", "доступна", x])]
    precise = ("Витрина Юг доступна.", [opened[1]])
    address = "Витрина Юг открыта."
    rows = []
    for text, witness in [
        ("Папка Луна сухая.", dry),
        ("Папка Луна хранится в витрине Юг.", placed),
        ("В теплице Искра растёт саженец Лён.", planted),
        ("Саженец Лён не больной.", healthy),
        ("Теплица Искра тёплая.", warm),
    ]:
        fact = tree(witness[1])
        rows.append(lesson(text, [fact], fact, True, positive=[witness]))
    rows.append(lesson(address, opened, opened[1], True, clarify=precise, positive=[accessible]))

    relic = tree(["+", "реликт", p], ["+", "сухая", p])
    define = "Если папка сухая, то она считается «реликт»."
    yes = ("Папка Луна — реликт.", ["+", "реликт", a])
    no = ("Папка Заря не считается «реликт».", ["-", "реликт", b])
    rows.append(lesson(define, [relic], relic, True, positive=[dry, yes], negative=[damp_b, no]))

    elite = tree(["+", "элита", s], ["+", "привит", s], ["-", "болен", s])
    qualify = "Когда саженец привит и он не болен, он называется «элита»."
    good = ("Саженец Лён это «элита».", ["+", "элита", c])
    poor = ("Саженец Клён не считается «элита».", ["-", "элита", d])
    graft_d = ("Саженец Клён привит.", ["+", "привит", d])
    rows.append(lesson(qualify, [elite], elite, True, positive=[healthy, graft, good],
                       negative=[graft_d, sick, poor]))

    sensitive = tree(["+", "элита", s], ["+", "привит", s], unless=["+", "болен", s])
    exception = "Если саженец привит, то он считается «элита», кроме случая, когда он болен."
    rows.append(lesson(exception, [sensitive], sensitive, True, positive=[graft, healthy, good],
                       negative=[graft_d, sick, poor]))

    housed = tree(["+", "зимовка", s], ["+", "в", s, t], ["+", "теплая", t])
    climate = "Если саженец растёт в теплице и она тёплая, то он считается «зимовка»."
    winter = ("Саженец Лён называется «зимовка».", ["+", "зимовка", c])
    summer = ("Саженец Клён не считается «зимовка».", ["-", "зимовка", d])
    rows.append(lesson(climate, [housed], housed, True, positive=[planted, warm, winter],
                       negative=[planted_d, cold, summer]))

    alternatives = [tree(["+", "резерв", p], ["+", "в", p, v], ["+", "опечатана", ref])
                    for ref in (v, p)]
    pronoun = "Когда папка лежит в витрине и она опечатана, папка считается «резерв»."
    clarify = ("Если витрина содержит папку и витрина опечатана, то папка называется «резерв».",
               alternatives[:1])
    stock = ("Папка Луна это «резерв».", ["+", "резерв", a])
    absent = ("Папка Заря не считается «резерв».", ["-", "резерв", b])
    rows.append(lesson(pronoun, alternatives, alternatives[0], True, clarify=clarify,
                       positive=[placed, sealed, stock], negative=[placed_b, unsealed, absent]))

    deny = tree(["-", "доступна", v], ["+", "опечатана", v])
    restriction = "Если витрина опечатана, то она не доступна."
    closed = ("Витрина Юг не доступна.", ["-", "доступна", x])
    public = ("Витрина Север доступна.", ["+", "доступна", y])
    rows.append(lesson(restriction, [deny], deny, True, positive=[sealed, closed],
                       negative=[unsealed, public]))

    # Consent without adequate support. Same spelling, other name, opposite sign,
    # missing condition, wrong join and contradictions are distinct controls.
    fact = tree(dry[1])
    for witnesses in ([], [damp], [("Папка Заря сухая.", ["+", "сухая", b])], [dry, damp]):
        rows.append(lesson("Папка Луна сухая.", [fact], fact, False, positive=witnesses))
    rows.append(lesson(define, [relic], relic, False, positive=[dry, yes]))
    rows.append(lesson(define, [relic], relic, False, positive=[dry, yes],
                       negative=[("Папка Заря сухая.", ["+", "сухая", b]), no]))
    rows.append(lesson(qualify, [elite], elite, False, positive=[graft, healthy, good],
                       negative=[ungrafted, sick, ("Саженец Клён считается «элита».", ["+", "элита", d])]))
    rows.append(lesson(exception, [sensitive], sensitive, False, positive=[graft, good],
                       negative=[graft_d, sick, poor]))
    rows.append(lesson(exception, [sensitive], sensitive, False,
                       positive=[graft, healthy, ("Саженец Лён болен.", ["+", "болен", c]), good],
                       negative=[graft_d, sick, poor]))
    rows.append(lesson(climate, [housed], housed, False,
                       positive=[planted, ("Теплица Вега тёплая.", ["+", "теплая", w]), winter],
                       negative=[planted_d, cold, summer]))
    rows.append(lesson(pronoun, alternatives, alternatives[0], False, clarify=clarify,
                       positive=[placed, ("Папка Луна опечатана.", ["+", "опечатана", a]), stock],
                       negative=[placed_b, unsealed, absent]))

    # Explicit refusal, unresolved ambiguity, unrelated clarification and unsupported scope.
    rows.append(lesson(define, [relic], relic, False, consent=False,
                       positive=[dry, yes], negative=[damp_b, no]))
    rows.append(lesson(address, opened, opened[1], False, consent=False,
                       clarify=precise, positive=[accessible]))
    rows.append(lesson(pronoun, alternatives, None, False,
                       positive=[placed, sealed, stock], negative=[placed_b, unsealed, absent]))
    rows.append(lesson(address, opened, None, False, clarify=(public[0], [tree(public[1])]),
                       positive=[accessible]))
    rows.append(lesson("Не всякая папка сухая.", [], None, False))
    return rows
