"""Open B01 courses. Hand-labelled outcomes for the plant nursery."""


# Both spellings require an explicit negative observation of the inspection.
BASE = ("Если саженец растет в теплице и саженец привит, то он не считается «эталон», "
        "кроме случая, когда теплица проверена.")
EXPLICIT = ("Когда теплица не проверена и саженец привит и теплица содержит саженец, "
            "саженец не считается «эталон».")
A = ("Если саженец болен и саженец растет в теплице и саженец привит, "
     "то он не считается «эталон», кроме случая, когда теплица проверена.")
B = ("Когда теплица закрыта и саженец привит и теплица содержит саженец, "
     "саженец не считается «эталон», кроме случая, когда теплица проверена.")
B_EXPLICIT = ("Если саженец привит и теплица не проверена и саженец находится в теплице "
              "и теплица закрыта, то он не считается «эталон».")


def _lesson(text, positive, negative, probe=(), approve=False):
    return dict(text=text, clarify=None, consent=True, positive=positive, negative=negative,
                probe=list(probe), approve=approve)


def _supported(text):
    # The contrast differs on inspection, so it challenges none of BASE, A or B.
    return _lesson(text, [
        "Теплица Нива содержит саженец Гранат.", "Саженец Гранат привит.",
        "Саженец Гранат болен.", "Теплица Нива закрыта.", "Теплица Нива не проверена.",
        "Саженец Гранат не считается «эталон».",
    ], [
        "В теплице Волга растет саженец Ирбис.", "Саженец Ирбис привит.",
        "Саженец Ирбис болен.", "Теплица Волга закрыта.", "Теплица Волга проверена.",
        "Саженец Ирбис — эталон.",
    ])


# The first counterexample has neither addition. The probe has B alone.
PROBE = ("В теплице Тайга растет саженец Самур.", "Саженец Самур привит.",
         "Саженец Самур не болен.", "Теплица Тайга закрыта.",
         "Теплица Тайга не проверена.", "Саженец Самур — эталон.")


def _revision(text=BASE, probe=PROBE, approve=True):
    return _lesson(text, [
        "Саженец Алмаз растет в теплице Ладога.", "Саженец Алмаз привит.",
        "Теплица Ладога не проверена.", "Теплица Ладога закрыта.",
        "Саженец Алмаз болен.", "Саженец Алмаз не считается «эталон».",
    ], [
        "Теплица Весна вмещает саженец Опал.", "Саженец Опал привит.",
        "Теплица Весна не проверена.", "Теплица Весна не закрыта.",
        "Саженец Опал не болен.", "Саженец Опал — эталон.",
    ], probe, approve)


def _dependent():
    return _lesson("Если саженец не считается «эталон», то он считается «резерв».",
                   ["Саженец Яхонт не считается «эталон».", "Саженец Яхонт — резерв."],
                   ["Саженец Агат — эталон.", "Саженец Агат не считается «резерв»."])


def _independent():
    return _lesson("Когда саженец сухой, он не считается «эталон».",
                   ["Саженец Сокол сух.", "Саженец Сокол не считается «эталон»."],
                   ["Саженец Беркут не сухой.", "Саженец Беркут — эталон."])


GOAL = "Саженец Малахит — эталон?"
NEGATED = "Саженец Малахит не считается «эталон»?"
NEXT = "Саженец Малахит называется «резерв»?"
PAIR = ("Теплица Дюна содержит саженец Малахит.", "Саженец Малахит привит.")
READY = (*PAIR, "Теплица Дюна не проверена.")
SICK = "Саженец Малахит болен."
CLOSED = "Теплица Дюна закрыта."
ONLY_A = (*READY, SICK, "Теплица Дюна не закрыта.")
ONLY_B = (*READY, "Саженец Малахит не болен.", CLOSED)
BOTH = (*READY, SICK, CLOSED)
NEITHER = (*READY, "Саженец Малахит не болен.", "Теплица Дюна не закрыта.")
DRY = ("Саженец Малахит сух.",)


def _ask(query, context, narrow, expanded, withdraw=(), *, independent=False):
    question = dict(query=query, context=list(context), withdraw=list(withdraw))
    return question, narrow, expanded, independent


def _revised(revision, versions_b):
    # Only the two expanded modes hear the probe. Withdrawing the approved
    # refinement does not retract the observation which defeated B.
    return [
        _ask(GOAL, ONLY_B, False, None),
        _ask(NEGATED, ONLY_B, True, None),
        _ask(NEXT, ONLY_B, True, None),
        _ask(GOAL, BOTH, False, False),
        _ask(NEXT, BOTH, True, True),
        _ask(NEGATED, ONLY_A, None, True),
        _ask(NEXT, ONLY_A, None, True),
        _ask(GOAL, BOTH, False, None, (revision,)),
        _ask(NEXT, ONLY_B, True, None, (revision,)),
        _ask(GOAL, BOTH, None, False, versions_b),
        _ask(GOAL, NEITHER, None, None),
    ]


def _unresolved():
    return [
        _ask(GOAL, ONLY_B, False, False),
        _ask(NEXT, ONLY_B, True, True),
        _ask(GOAL, BOTH, False, False),
        _ask(NEGATED, ONLY_A, None, None),
        _ask(NEXT, ONLY_A, None, None),
        _ask(GOAL, NEITHER, None, None),
    ]


def _case(name, rules, rows, blocked, narrow=()):
    dependent, separate = len(rules), len(rules) + 1
    checks = [
        _ask(GOAL, (*PAIR, SICK, CLOSED), None, None),
        _ask(GOAL, (*PAIR, SICK, CLOSED, "Теплица Дюна проверена."), None, None),
        _ask(NEXT, (*PAIR, SICK, CLOSED, "Теплица Гора не проверена."), None, None),
        _ask(GOAL, (*READY, "Теплица Гора закрыта.", "Саженец Хрусталь болен."), None, None),
        _ask(GOAL, DRY, False, False, independent=True),
        _ask(NEXT, DRY, True, True, independent=True),
        _ask(NEGATED, DRY, None, None, (separate,)),
        _ask(NEXT, DRY, None, None, (dependent,)),
        _ask(GOAL, (*ONLY_B, *DRY), False, False, independent=True),
    ]
    questions, limited, expanded, controls = zip(*(rows + checks), strict=True)
    return dict(
        course=dict(id=name, lessons=[*rules, _dependent(), _independent()]),
        questions=list(questions),
        expected=dict(narrow=list(limited), adaptive=list(expanded), full=list(expanded)),
        blocked=dict(narrow=list(narrow), adaptive=list(blocked), full=list(blocked)),
        independent=[i for i, control in enumerate(controls) if control],
    )


def cases():
    missing_inspection = (*PROBE[:4], PROBE[-1])
    wrong_relation = ("Саженец Самур не растет в теплице Тайга.", *PROBE[1:])
    return [
        _case("g01", [_supported(B), _revision()], _revised(1, [0]), [0]),
        _case("g02", [_revision(), _supported(B)], _revised(0, [1]), [1]),
        # A reordered B on either side of the revision, in both spellings.
        _case("g03", [_supported(B_EXPLICIT), _revision(), _supported(B)],
              _revised(1, [0, 2]) + [
                  _ask(GOAL, ONLY_B, False, None, (0,)),
                  _ask(GOAL, ONLY_B, False, None, (2,)),
              ], [0, 2]),
        # The base rule itself is refuted even in narrow mode.
        _case("g04", [_supported(BASE), _supported(B), _revision(EXPLICIT), _supported(EXPLICIT)],
              _revised(2, [1]) + [_ask(GOAL, NEITHER, None, None, (2,))],
              [0, 1, 3], narrow=[0, 3]),
        _case("g05", [_supported(B), _revision(probe=missing_inspection)],
              _unresolved(), []),
        _case("g06", [_revision(probe=wrong_relation), _supported(B_EXPLICIT)],
              _unresolved(), []),
        # Refusing to store A is not a retraction of the evidence against B.
        _case("g07", [_supported(B_EXPLICIT), _revision(EXPLICIT, approve=False)], [
            _ask(GOAL, ONLY_B, False, None),
            _ask(NEXT, ONLY_B, True, None),
            _ask(GOAL, BOTH, False, None),
            _ask(NEGATED, ONLY_A, None, None),
            _ask(NEXT, BOTH, True, None, (1,)),
        ], [0]),
        # An independently taught A survives withdrawal of the revision.
        _case("g08", [_supported(B), _revision(), _supported(A)], [
            _ask(GOAL, ONLY_B, False, None),
            _ask(GOAL, BOTH, False, False),
            _ask(NEXT, ONLY_A, True, True, (1,), independent=True),
            _ask(GOAL, ONLY_A, None, False, (2,)),
            _ask(GOAL, ONLY_A, None, None, (1, 2)),
            _ask(NEXT, BOTH, True, None, (1, 2)),
        ], [0]),
        # Illness is unknown in the probe. Every premise of B is still observed.
        _case("g09", [_supported(B), _revision(probe=(*PROBE[:2], *PROBE[3:]))], [
            _ask(GOAL, ONLY_B, False, None),
            _ask(NEGATED, (*READY, CLOSED), True, None),
            _ask(NEXT, ONLY_B, True, None),
            _ask(GOAL, BOTH, False, None),
            _ask(NEXT, BOTH, True, None, (1,)),
            _ask(NEGATED, ONLY_A, None, None),
            _ask(NEXT, ONLY_A, None, None),
            _ask(GOAL, ONLY_B, None, None, (0,)),
        ], [0]),
        # The probe gives an outcome for a different seedling.
        _case("g10", [_supported(B), _revision(probe=(*PROBE[:-1], "Саженец Сапфир — эталон."))],
              _unresolved() + [
                  _ask(NEGATED, (*READY, CLOSED), True, True),
                  _ask(GOAL, ONLY_B, False, False, (1,)),
                  _ask(GOAL, ONLY_B, None, None, (0,)),
              ], []),
        _opposite_head(),
    ]


def _opposite_head():
    # B itself is only a candidate. Its positive counterpart is a separate
    # lesson, so narrow has no competing negative conclusion even on BOTH.
    positive_b = _lesson(
        "Когда теплица закрыта и саженец привит и теплица содержит саженец, "
        "саженец считается «эталон», кроме случая, когда теплица проверена.",
        ["Теплица Заря закрыта.", "Саженец Топаз привит.", "Теплица Заря содержит саженец Топаз.",
         "Теплица Заря не проверена.", "Саженец Топаз — эталон."],
        ["Теплица Искра закрыта.", "Саженец Оникс привит.", "Саженец Оникс растет в теплице Искра.",
         "Теплица Искра проверена.", "Саженец Оникс не считается «эталон»."],
    )
    rows = [
        _ask(GOAL, ONLY_B, True, True, independent=True),
        _ask(NEGATED, ONLY_B, False, False, independent=True),
        _ask(NEXT, ONLY_B, None, None),
        _ask(GOAL, ONLY_A, None, False),
        _ask(NEXT, ONLY_A, None, True),
        _ask(GOAL, BOTH, True, None),
        _ask(NEXT, BOTH, None, None),
        _ask(GOAL, BOTH, True, True, (0,), independent=True),
        _ask(GOAL, BOTH, None, False, (1,)),
        _ask(NEXT, BOTH, None, True, (1,)),
        _ask(GOAL, ONLY_B, None, None, (1,)),
        _ask(GOAL, (*PAIR, CLOSED), None, None),
        _ask(GOAL, (*PAIR, CLOSED, "Теплица Дюна проверена."), None, None),
        _ask(GOAL, (*READY, "Теплица Гора закрыта."), None, None),
    ]
    questions, limited, expanded, controls = zip(*rows, strict=True)
    return dict(
        course=dict(id="g11", lessons=[_revision(), positive_b, _dependent()]),
        questions=list(questions),
        expected=dict(narrow=list(limited), adaptive=list(expanded), full=list(expanded)),
        blocked=dict(narrow=[], adaptive=[], full=[]),
        independent=[i for i, control in enumerate(controls) if control],
    )
