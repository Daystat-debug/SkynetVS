"""One paired three-step construction. No imports from the parser or prover."""
from itertools import product


def make(domain, rename, position, order, lessons, noise):
    obj, site, loc, acc, checked, avail = (
        ("папка", "витрина", "витрине", "папку", "проверена", "доступна"),
        ("саженец", "теплица", "теплице", "саженец", "проверен", "доступен"))[domain]
    x, y = obj.title(), site.title()
    pair = ("Еж", "Ёж")[:: -1 if rename else 1]
    a, b = [f"{x} {n}" for n in pair]
    c, d = [f"{y} {n}" for n in pair]
    one, two = f"{x} Гранит", f"{x} Полюс"
    u, v = f"{y} Штиль", f"{y} Бриз"

    def lesson(body, head, pos, neg, exception=""):
        return dict(text=f"Если {body}, то {head}{exception}.", clarify=None, consent=True,
                    positive=pos, negative=neg)

    conditions = [f"{site} освещена", f"{site} не закрыта"]
    rules = [
        lesson(" и ".join(conditions[::-1] if order else conditions), f"{site} считается «маяк»",
               [u+" освещена.", u+" не закрыта.", u+" — маяк."],
               [v+" не освещена.", v+" не закрыта.", v+" — не маяк."]),
        lesson(f"{obj} {checked}", f"{obj} считается «дозор»",
               [one+" "+checked+".", one+" — дозор."],
               [two+" не "+checked+".", two+" — не дозор."]),
        lesson(f"{obj} находится в {loc} и {site} называется «маяк» и {obj} считается «дозор»",
               f"{obj} называется «форпост»",
               [f"{one} находится в {loc} Штиль.", u+" — маяк.", one+" — дозор.", one+" — форпост."],
               [f"{two} находится в {loc} Бриз.", v+" — не маяк.", two+" — дозор.", two+" — не форпост."]),
        lesson(f"{obj} называется «форпост»", f"{obj} не {avail}",
               [one+" — форпост.", one+" — не пауза.", one+" не "+avail+"."],
               [two+" — форпост.", two+" — пауза.", two+" "+avail+"."],
               f", кроме случая, когда {obj} считается «пауза»")]
    if lessons:
        rules[0], rules[1] = rules[1], rules[0]
    relation = f"{a} находится в {loc} {pair[0]}."
    data = [relation, c+" освещена.", c+" не закрыта.", a+" "+checked+".", a+" — не пауза."]
    spare = [f"{b} находится в {loc} {pair[1]}.", d+" не освещена.",
             b+" "+checked+".", c+(" не" if noise else "")+" опечатана."]
    tasks, gold, labels = [], [], []

    def add(tag, expected, given=data, query=None, drop=()):
        context = spare + given if position else given + spare
        tasks.append(dict(context=context, query=query or a+" "+avail+"?", withdraw=list(drop)))
        gold.append(expected)
        labels.append(tag)

    add("three", False)
    add("negative", True, query=a+" не "+avail+"?")
    add("reverse", False, [f"{c} содержит {acc} {pair[0]}.", *data[1:]])
    add("crossed", None, [f"{a} находится в {loc} {pair[1]}.", *data[1:]])
    add("alternative", False, [f"{a} находится в {loc} {pair[1]}.", *data])
    add("no_link", None, data[1:])
    add("unknown", None, data[:-1])
    add("exception", None, data[:-1]+[a+" — пауза."])
    add("conflict", None, data+[c+" — не маяк."])
    add("withdraw", None, drop=[lessons])
    add("other_branch", True, query=a+" — дозор?", drop=[lessons])
    add("same_query_positive", True, data[:-1]+[a+" "+avail+"."])
    add("literal", True, query=c+" освещена.")
    add("missing_negative", None, data[:2]+data[3:])
    add("counterfact", False, query=c+" закрыта?")
    add("new_target", None, query=b+" "+avail+"?")
    factors = [domain, rename, position, order, lessons, noise]
    return dict(id="grid"+"".join(map(str, factors)), factors=factors, lessons=rules,
                labels=labels, questions=tasks, gold=gold)


def cases():
    return [make(*bits) for bits in product(range(2), repeat=6)]
