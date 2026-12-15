"""Known counterexample, scope-only regression and unchanged v1 observations."""
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
DOC = HERE.parents[1] / "docs/desktop/safe-learning"
sys.path.insert(0, str(HERE))
import language
import language_v2
from check42 import verify
from cognitive_core import digest
from engine42 import project
from pack import encode, save, write_gz

SENSE = ("отперта", "доступна")


def sample(sense, typed, initial=False):
    if typed:
        return [dict(body=[["+", name, "?папка"]], head=["+", "дублет", "?папка"],
                     unless=None) for name in (SENSE if initial else (SENSE[sense],))]
    adjective = "открыта" if initial else SENSE[sense]
    return f"Если папка {adjective}, то папка считается «дублет»."


def examples(sense, typed):
    name = SENSE[sense]
    if typed:
        return dict(positive=[["+", name, "папка:река"], ["+", "дублет", "папка:река"]],
                    negative=[["-", name, "папка:луг"], ["-", "дублет", "папка:луг"]])
    return dict(positive=[f"Папка Река {name}.", "Папка Река считается «дублет»."],
                negative=[f"Папка Луг не {name}.", "Папка Луг не считается «дублет»."])


def course(sense, witness, hint, typed):
    def move(n, period, teacher):
        if typed:
            return dict(action="rescope", target=n, destination=period, **teacher)
        return dict(text=f"Правило урока {n} действует только в условиях {period.upper()}.", **teacher)

    def visit(period, positive, switch):
        if typed:
            order = dict(action="switch", period=period) if switch else dict(action="ask")
            return dict(order, query=["+", "дублет", "папка:лира"],
                        context=[["+", SENSE[positive], "папка:лира"],
                                 ["-", SENSE[1-positive], "папка:лира"]])
        return dict(text=f"Теперь условия {period.upper()}." if switch else "",
                    query="Папка Лира считается «дублет»?",
                    context=[f"Папка Лира {SENSE[positive]}.", f"Папка Лира не {SENSE[1-positive]}."])

    start = dict(text=sample(sense, typed, True), clarify=sample(sense, typed), **examples(sense, typed))
    if typed:
        start["action"] = "learn"
    second = move(1, "б", examples(witness, typed))
    if hint is not None:
        second["clarify"] = sample(hint, typed)
    events = [start, second, visit("б", sense, True), visit("б", 1-sense, False)]
    if sense == witness:
        events.extend([move(2, "в", examples(sense, typed)),
                       visit("в", sense, True), visit("в", 1-sense, False)])
    return events


def inspect(sense, witness, hint, typed):
    events = course(sense, witness, hint, typed)
    expected_events = course(sense, witness, hint, True)
    answer = language_v2.run(iter(events), structured=typed)
    rows = project(answer["book"], typed)
    costs = [4, 3, 0, 0] + ([3, 0, 0] if sense == witness else [])
    assert len(rows) == 2 + int(sense == witness)
    for i, record in enumerate(answer["book"]):
        session = record["session"]
        assert record["period"] == "абв"[i] and session["tree"] == sample(sense, True)[0]
        assert session["usable"] == (i == 0 or sense == witness)
        kinds = ([] if i else ["clarify"]) + ["consent", "positive", "negative"]
        for n, (turn, name) in enumerate(zip(session["history"], kinds, strict=True)):
            q = turn["question"].copy()
            ticket = q.pop("ticket")
            assert q["kind"] == name and turn["reply"]["ticket"] == ticket
            assert ticket == digest([session["episode"], n+1, session["history"][:n], q])
    decisions = []
    for n, (event, cost, step) in enumerate(zip(expected_events, costs, answer["steps"], strict=True)):
        latest = 0 if n == 0 else 1 if n < 4 else 2
        assert step["cost"] == cost and step["total"] == sum(costs[:n+1])
        assert step["action"] == event["action"] and step["withdraw"] == list(range(latest))
        assert not step["retract"] and step["period"] == ("а" if n < 2 else "б" if n < 5 else "в")
        if "query" not in event:
            assert step["answer"] is None
            continue
        result = step["answer"]
        query = dict(source="class", at=latest+1, period=step["period"], goal=event["query"],
                     context=event["context"], withdraw=list(range(latest)), retract=[])
        assert all(result[k] == value for k, value in query.items())
        verify(rows[:latest+1], query, result)
        yes = sense == witness and n in (2, 5)
        assert result["state"] == ("yes" if yes else "insufficient")
        assert result["supports"] == {"+": [[latest]] if yes else [], "-": []}
        decisions.append(result["state"])
    return dict(events=events, output=answer, decisions=decisions, paid=sum(costs))


def read(name):
    data = (DOC / name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)


def prior():
    result = {}
    for kind in ("text", "structured", "history", "events", "structures"):
        if kind in ("events", "structures"):
            sessions = read("held-"+kind+".json.gz")
            inputs = read("held-"+kind+".json")
            pairs = [(inputs[k], v) for k, v in sessions.items()]
        else:
            original = read("lang-"+kind+".json.gz")
            sessions = original if isinstance(original, list) else original.values()
            pairs = [(s["events"], dict(book=s["book"], steps=s["steps"])) for s in sessions]
        assert len(pairs) == (24 if kind == "history" else 3)
        for events, expected in pairs:
            run = language_v2.run(iter(events), structured=kind in ("structured", "structures"))
            assert encode(run) == encode(expected)
        result[kind] = dict(courses=len(pairs), steps=sum(len(e) for e, _ in pairs))
    return result


def main(dest):
    if not __debug__:
        raise SystemExit("Run without -O")
    dest.mkdir()
    original = read("scope-first.json")
    events = original["events"]
    assert sha256(encode(original)).hexdigest() == "21001a3091b7aa5b42a63f919c8dfd40afe7f8fc487f01b771bb4468045178a7"
    assert encode(language.run(events)) == encode(original["output"])
    fixed = language_v2.run(events)
    assert fixed["steps"][-1]["answer"]["state"] == "insufficient"
    assert fixed["steps"][-1]["total"] == 7
    trials = []
    for s, w, h in product(range(2), range(2), (0, 1, None)):
        text = inspect(s, w, h, False)
        structured = inspect(s, w, h, True)
        assert text["decisions"] == structured["decisions"] and text["paid"] == structured["paid"]
        trials.append(dict(sense=s, witness=w, hint=h, text=text, structured=structured))
    data = dict(repaired=fixed, trials=trials)
    pins = [write_gz(dest / "scope.json.gz", encode(data))]
    save(dest / "scope-pins.json", pins)
    save(dest / "scope.json", dict(prior=prior(), per_channel=[
        [row["sense"], row["witness"], row["hint"], row["text"]["paid"], row["text"]["decisions"]]
        for row in trials]))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
