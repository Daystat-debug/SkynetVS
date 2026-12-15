"""Open CL4 probes. Handwritten judgments, no prediction code or previous fixtures."""
from copy import deepcopy


def lesson(text, yes, no=(), *, approve=False):
    return dict(text=text, clarify=None, consent=True, positive=list(yes),
                negative=list(no), probe=[], approve=approve)


def question(*context, withdraw=(), query="Саженец Янтарь — привой?"):
    return dict(context=list(context), query=query, withdraw=list(withdraw))


def cases():
    """Each question is a separate snapshot. Only the test runner sees the keys."""
    rows = []

    def add(key, lessons, questions, gold, note, *, boundary=False, narrow=None):
        row = dict(id=key, lessons=lessons, questions=questions, gold=gold,
                   boundary=boundary, note=note)
        if narrow is not None:
            row["overrides"] = {"narrow": narrow}
        rows.append(deepcopy(row))

    a = "Саженец Янтарь привит."
    b = "Саженец Янтарь проверен."
    c = "Саженец Янтарь не болен."
    plus = lesson(a, ["Саженец Янтарь привитый."])
    minus = lesson("Саженец Янтарь не привит.", ["Саженец Янтарь не привитый."])
    fact = "Саженец Янтарь привит?"
    rule = "Если саженец привит, то он называется «привой»."
    pair = "Если саженец привит и саженец проверен, то он называется «привой»."
    swap = "Когда саженец проверен и саженец привит, он считается «привой»."
    yes = ["Саженец Яхонт привит.", "Саженец Яхонт — привой."]
    no = ["Саженец Гранат не привит.", "Саженец Гранат — не привой."]
    counter = ["Саженец Рубин привит.", "Саженец Рубин — не привой."]
    yes_b = [*yes, "Саженец Яхонт проверен."]
    no_b = [*no, "Саженец Гранат проверен."]
    counter_b = [*counter, "Саженец Рубин проверен."]
    one = lesson(rule, yes, no)
    two = lesson(pair, yes_b, no_b)
    failed = lesson(rule, yes, counter)
    failed_pair = lesson(pair, yes_b, counter_b)
    q = question(a, b)

    add("edit", [plus, minus, one],
        [question(query=fact), question(), question(query=fact, withdraw=[0]),
         question(withdraw=[0]), question(query=fact, withdraw=[1]),
         question(withdraw=[1]), question(query=fact, withdraw=[0, 1])],
        [None, None, False, None, True, True, None],
        "Знаки конфликтуют. Отзыв конкретной версии меняет факт и зависимый результат.")
    add("unverified-edit", [plus, dict(minus, positive=[]), one],
        [question(query=fact), question(), question(query=fact, withdraw=[0])],
        [True, True, None], "Правка без второго свидетельства не получает допуска.")
    add("rule-conflict", [one, lesson(
        "Если саженец привит, то он не считается «привой».",
        counter, ["Саженец Алмаз не привит.", "Саженец Алмаз — привой."])],
        [question(a), question(a, withdraw=[0]), question(a, withdraw=[1])],
        [None, False, True], "Коллизия заключений, раздельный отзыв каждой версии.")
    add("no-contrast", [lesson(pair, yes_b, no)], [q], [None],
        "В контрасте нет знака проверки. Отсутствие знания нельзя заполнить.")
    add("weak-challenge", [two, lesson(pair, yes_b, counter)], [q], [True],
        "Рубин не имеет известного знака проверки, опровержения двух условий нет.")
    add("swap", [two, lesson(swap, yes_b, counter_b)], [q], [None],
        "Различается порядок тех же посылок.")
    add("repeat", [one, failed, one],
        [question(a), question(a, withdraw=[1]), question(a, withdraw=[0, 1])],
        [None, None, None], "Отзыв версии не снимает установленного опровержения.")
    add("repeat-before", [failed_pair, lesson(swap, yes_b, no_b)], [q], [None],
        "Опровержение предшествует первому успешному предложению с теми же условиями.")
    add("duplicate", [failed, lesson(
        "Если саженец привит и саженец привит, то саженец — привой.", yes, no)],
        [question(a)], [None], "Дублирование посылки не меняет её логическую силу.")
    except_ill = "Если саженец привит, то он считается «привой», кроме случая, когда он болен."
    yes_c = [*yes, "Саженец Яхонт не болен."]
    no_c = [*no, "Саженец Гранат не болен."]
    exception = lesson(except_ill, yes_c, no_c)
    add("exception", [exception],
        [question(a, c), question(a), question(a, "Саженец Янтарь болен."),
         question(a, c, "Саженец Янтарь болен.")], [True, None, None, None],
        "Нужно отдельное непротиворечивое свидетельство против исключения.")
    add("exception-swap", [exception, lesson(
        "Если саженец не болен и саженец привит, то он считается «привой».",
        yes_c, [*counter, "Саженец Рубин не болен."])],
        [question(a, c)], [None], "Отрицание исключения перенесено в посылки.")
    add("different-support", [one, failed, exception],
        [question(a), question(a, c), question(a, c, withdraw=[2])],
        [None, True, None], "Новая опора не опровергнута. Знак болезни Рубина неизвестен.")
    revision = lesson(rule, yes_b, [*counter, "Саженец Рубин не проверен."], approve=True)
    add("amend", [one, revision, one],
        [question(a), q, question(a, "Саженец Янтарь не проверен."),
         question(a, b, withdraw=[1])],
        [None, True, None, None], "Принятое уточнение с новой опорой переживает повтор старого.",
        narrow=[None] * 4)
    add("decline", [one, dict(revision, approve=False)], [q], [None],
        "Опровержение остаётся, но согласия на исправление нет.")

    # Stronger semantic requirement than the documented exact premise-set guard:
    # reject any proposed implication falsified by an earlier complete witness.
    # No teacher example becomes a fact of the query world.
    add("weaker", [failed_pair, one], [question(a)], [None],
        "В примере Рубин привит, проверен и не привой. Он также опровергает "
        "правило без проверки.", boundary=True)
    add("stronger", [lesson(rule, yes, counter_b), two], [q], [None],
        "Проверка уже выполнена в контрпримере Рубина. Её добавление не спасает правило.",
        boundary=True)
    add("unrelated-cycle", [plus, lesson(
        "Если саженец проверен, то он проверен.",
        ["Саженец Злато проверен."], ["Саженец Опал не проверен."])],
        [question(query=fact), question(query=fact, withdraw=[1])], [True, True],
        "Усиленное требование локальности. Цикл в проверке не связан с фактом прививки. "
        "Контракт CL4 предписывает общий отказ при цикле.", boundary=True)
    return rows
