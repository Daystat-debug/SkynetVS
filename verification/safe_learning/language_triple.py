"""Transfer of one bounded experiment. No free-text rule revision in this model."""
from itertools import combinations

from cl4_dialogue import question, receive, respond
from cognitive_core import digest
from language42 import atoms


WORDS = ("суха", "закрыта", "опечатана", "освещена", "проверена", "доступна")
PROPS = ("сухая", *WORDS[1:])
PAIRS = tuple(n for n in range(64) if n.bit_count() == 2)


def _observe(reply, world):
    facts = atoms(world)
    label = atoms([reply])
    if not facts or not label or len(facts) != 6:
        raise ValueError("unreadable example")
    entity = facts[0][-1]
    if not entity.startswith("папка:") or any(a[2:] != [entity] for a in facts):
        raise ValueError("feature owner")
    if len(set(a[1] for a in facts)) != 6 or set(a[1] for a in facts) != set(PROPS):
        raise ValueError("incomplete mask")
    if label[0][1:] != ["дублет", entity]:
        raise ValueError("label owner")
    mask = sum(1 << PROPS.index(a[1]) for a in facts if a[0] == "+")
    return dict(object=entity, mask=mask, value=label[0][0] == "+")


def _learn(pair, teacher):
    state = dict(episode=digest(["triple", pair]), history=[], cost=0)
    objects, survivors = [], []
    for name in ("Василёк", "Фиалка", "Мак"):
        world = [f"Папка {name} " + ("" if pair & (1 << j) else "не ") + word + "."
                 for j, word in enumerate(WORDS)]
        q = question(state, "label", f"Папка {name} — дублет?", world)
        raw = receive(state, respond(q, teacher(name)))
        row = _observe(raw, world)
        if row["object"] != "папка:" + name.lower() or row["mask"] != pair:
            raise ValueError("translation")
        objects.append(row)
        survivors.append([p for p in PAIRS if sum(
            ((p & r["mask"]) == p) != r["value"] for r in objects) <= 1])
    if len({r["object"] for r in objects}) != 3:
        raise ValueError("duplicate object")
    result = survivors[-1][0] if len(survivors[-1]) == 1 else None
    return dict(trace=state["history"], cost=state["cost"], observations=objects,
                compatible=survivors, answer=result)


def _audit(entry):
    """Independent enumeration by generating the four possible transcripts per hypothesis."""
    expected = [entry["truth"] == entry["shown"]] * 3
    for pos in entry["flips"]:
        expected[pos] = not expected[pos]
    assert [r["value"] for r in entry["observations"]] == expected
    assert len(entry["trace"]) == entry["cost"] == 3
    assert all(t["question"]["ticket"] == t["reply"]["ticket"] for t in entry["trace"])
    reasons = []
    for size, accepted in enumerate(entry["compatible"], 1):
        possible = {}
        for a, b in combinations(range(6), 2):
            h = (1 << a) + (1 << b)
            base = h == entry["shown"]
            for lie in (None, *range(size)):
                if [base ^ (lie == j) for j in range(size)] == expected[:size]:
                    possible.setdefault(h, []).append(lie)
        assert sorted(possible) == accepted
        reasons.append({str(k): v for k, v in possible.items()})
    assert entry["answer"] == (entry["shown"] if sum(expected) >= 2 else None)
    if entry["group"] == "bounded":
        assert entry["truth"] in accepted
        assert entry["answer"] in (None, entry["truth"])
        assert len(accepted) == (1 if entry["answer"] else 14)
    entry["positions"] = reasons


def _trial(shown, truth, flips, group):
    calls = []

    def teacher(name):
        bit = truth & shown == truth
        if group == "echo" and calls:
            bit = calls[0]
        elif len(calls) in flips:
            bit = not bit
        calls.append(bit)
        return f"Папка {name} — " + ("" if bit else "не ") + "дублет."

    output = _learn(shown, teacher)
    entry = dict(output, shown=shown, truth=truth, flips=flips, group=group)
    _audit(entry)
    return entry


def experiment():
    rows = [_trial(shown, truth, flips, "bounded") for shown in PAIRS for truth in PAIRS
            for flips in ([], [0], [1], [2])]
    noise = [_trial(3, 5, [0, 1], "two"), _trial(3, 5, [0, 1, 2], "echo")]
    assert all(r["answer"] == 3 != r["truth"] for r in noise)
    issued = [r for r in rows if r["answer"] is not None]
    summary = dict(trials=len(rows), cost=sum(r["cost"] for r in rows),
                   correct=sum(r["answer"] == r["truth"] for r in issued),
                   false=sum(r["answer"] != r["truth"] for r in issued),
                   abstain=len(rows) - len(issued), violations=[r["group"] for r in noise])
    assert summary == dict(trials=900, cost=2700, correct=60, false=0, abstain=840,
                           violations=["two", "echo"])
    return dict(bounded=rows, outside=noise), summary
