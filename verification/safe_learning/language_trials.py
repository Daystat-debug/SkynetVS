"""Reproduce the open Russian-dialogue experiment in one new output directory."""
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import language
from pack import encode, save, write_gz
from language_cases import DOMAINS, correction, dialogue
from language_triple import experiment
from check42 import verify
from cognitive_core import digest
from engine42 import project, train
from reader42 import predict, russian


METHODS = ("static", "scratch", "exact", "stripped", "empty")
STATES = ("yes yes yes conflict no suspended yes yes yes yes insufficient insufficient "
          "yes insufficient yes insufficient yes yes language").split()
ADMITTED = [[0], [0, 1], [0, 1, 2], [0, 1, 2], [0, 1, 2], [3], [3], [0, 1, 2],
            [0, 2], [0], [4], [4], [4], [], [5], [], [5], [5], [5]]


def _run(events, typed=False):
    return dict(events=events, **language.run(events, structured=typed))


def _verify(course, typed=False):
    rows = project(course["book"], typed)
    paid, at = 0, 0
    probes = []
    for event, step in zip(course["events"], course["steps"], strict=True):
        if step["index"] is not None:
            assert step["index"] == at
            session = course["book"][at]["session"]
            history = session["history"]
            assert session["cost"] == step["cost"] == len(history) == 3
            assert session["status"] == "supported"
            assert [r["question"]["kind"] for r in history] == ["consent", "positive", "negative"]
            for j, turn in enumerate(history):
                q, r = turn["question"], turn["reply"]
                prompt = {k: v for k, v in q.items() if k != "ticket"}
                ticket = digest([session["episode"], j+1, history[:j], prompt])
                assert q["ticket"] == r["ticket"] == ticket
                assert q["proposal"] == r["proposal"] == digest(q["choices"])
                assert r["value"] == event[q["kind"]]
            paid += len(history)
            at += 1
        else:
            assert step["cost"] == 0
        assert step["total"] == paid
        answer = step["answer"]
        if "query" not in event:
            assert answer is None
            continue
        assert answer["at"] == at and answer["period"] == step["period"]
        for k in ("withdraw", "retract"):
            assert step[k] == answer[k]
        for k, value in step["admit"].items():
            assert answer[k] == value
        verify(rows[:at], answer, answer)
        latest = next((i for i in reversed(range(at)) if rows[i]["period"] == step["period"]), None)
        probes.append(dict(state=answer["state"], memory=answer["memory"], total=paid,
                           scratch_cost=course["book"][latest]["session"]["cost"] if latest is not None else 0,
                           **{key: answer[key] for key in METHODS}))
    assert at == len(rows)
    return probes


def _score(probes, states):
    pairs = [(r, {"yes": True, "no": False}.get(s)) for r, s in zip(probes, states, strict=True)]
    actual = [(r, expected) for r, expected in pairs if expected is not None]
    abstain = [r for r, expected in pairs if expected is None]
    comparisons = {}
    for key in ("memory", *METHODS):
        comparisons[key] = dict(correct=sum(r[key] is y for r, y in actual),
                                missed=sum(r[key] is None for r, y in actual),
                                wrong=sum(r[key] is not None and r[key] is not y for r, y in actual),
                                unsafe=sum(r[key] is not None for r in abstain),
                                wins=sum(r["memory"] is y and r[key] is not y for r, y in actual),
                                losses=sum(r["memory"] is not y and r[key] is y for r, y in actual))
    assert comparisons["memory"]["correct"] == len(actual) and comparisons["memory"]["unsafe"] == 0
    return dict(probes=len(probes), states=dict(Counter(r["state"] for r in probes)),
                required=len(actual), abstain=len(abstain), comparisons=comparisons)


def _development(text, typed):
    """Check all declared transitions against the open design and both encodings."""
    probes = _verify(text)
    _verify(typed, True)
    channels = [project(text["book"]), project(typed["book"], True)]
    for left, right in zip(*channels, strict=True):
        for k in ("tree", "usable", "source", "period", "samples"):
            assert left[k] == right[k]
    witnesses = [r["samples"]["positive"] for r in channels[0][:3]]
    assert len({tuple(a[2:] for a in map(tuple, facts)) for facts in witnesses}) == 3
    assert len({f[-1][2] for f in witnesses}) == 3
    for i, (left, right, event, expected, admitted) in enumerate(zip(
            text["steps"], typed["steps"], typed["events"], STATES, ADMITTED, strict=True)):
        for k in left.keys() - {"admit", "answer"}:
            assert left[k] == right[k]
        for k in ("action", "target", "kind", "destination"):
            assert left[k] == event.get(k)
        assert left["period"] == ("б" if i in (14, 16, 17, 18) else "а")
        assert left["withdraw"] == [j for n, j in ((8, 1), (9, 2), (10, 0), (13, 4)) if i >= n]
        assert left["retract"] == ([[3, "negative"]] if i >= 7 else [])
        assert left["admit"]["admitted"] == admitted
        assert left["admit"]["lost_support"] == ([3] if 7 <= i <= 13 or i == 15 else [])
        expected_blocks = {str(j): [[3, "negative"]] for j in range(3)} if i in (5, 6) else {}
        assert left["admit"]["blocked"] == expected_blocks
        answer = left["answer"]
        for k in ("goal", "context", "memory", "static", "scratch", "empty", "supports",
                  "state", "alternative", "blocked", "admitted", "lost_support"):
            assert answer[k] == right["answer"][k]
        assert answer["goal"] == event["query"] and answer["context"] == event["context"]
        assert answer["state"] == expected and answer["alternative"] == (i == 6)
        assert answer["memory"] is {"yes": True, "no": False}.get(expected)
        if i in (0, 1, 2):
            assert left["corroboration"]["0"] == (["альфа"] if i < 2 else ["альфа", "бета"])
        if i == 6:
            assert answer["supports"]["+"] == [[3]]
        if i == 7:
            assert answer["supports"]["+"] == [[0], [1], [2]]
    result = _score(probes, STATES)
    for k in ("exact", "scratch"):
        assert result["comparisons"][k]["wins"] > 0
    return dict(result, states_checked=len(STATES), alternatives=1, paid=probes[-1]["total"],
                scratch_by_probe=[r["scratch_cost"] for r in probes])


def _legacy(text):
    record = dict(issuer="registrar", serial=1, received=9, effective=10, text=text)
    return predict(dict(until=10, initial="A", events=[record]), russian)


def _original_versions(events):
    """Recreate the old audit identifiers separately, including the empty probe slot."""
    lessons = []
    for i, t in enumerate(r for r in events if "positive" in r):
        text = t["text"].removeprefix("Исправляю правило третьего урока. ")
        lesson = {k: t[k] for k in ("consent", "clarify", "positive", "negative")}
        lessons.append(dict(lesson, text=text, source="archive", period=f"p{3 if i == 9 else i+1}",
                            probe=[], approve=False))
    book = train(dict(id="archive", lessons=lessons), "adaptive")
    return [book[j]["version"] for j in (2, 9)]


def _history(courses):
    reference = HERE.parents[1] / "docs" / "desktop" / "memory42" / "amend42.json"
    old = json.loads(reference.read_bytes())
    # Match the complete multiset, including repeated formula pairs.
    def key(row):
        return encode([row[k] for k in ("original", "correction", "changes", "cost", "versions")])

    expected = Counter(key(row) for row in old)
    assert len(old) == len(courses) == 24
    seen = Counter()
    probes = []
    for course in courses:
        path = _verify(course)
        assert [p["state"] for p in path] == ["yes", "insufficient", "yes"]
        assert [p["total"] for p in path] == [27, 30, 30]
        assert all(p["scratch_cost"] == 3 for p in path)
        assert course["legacy"]["reason"] == "Не удалось разобрать сообщение регистратора."
        probes.extend(path)
        steps = course["steps"][-3:]
        assert steps[1]["action"] == "replace" and steps[1]["target"] == 3
        assert steps[1]["index"] == 9
        changes = []
        for event, step in zip(course["events"][-3:], steps, strict=True):
            answer = step["answer"]
            assert answer["period"] == "в" and answer["supports"]["-"] == []
            question = dict(query=event["query"], context=event["context"], period="p3", source="archive",
                            at=answer["at"], withdraw=answer["withdraw"], retract=answer["retract"])
            changes.append(dict(question=question, decision=answer["memory"], supports=answer["supports"]["+"]))
        seen[key(dict(original=course["book"][2]["session"]["source"]["quote"],
                      correction=course["events"][-2]["text"], cost=steps[1]["cost"], changes=changes,
                      versions=_original_versions(course["events"])))] += 1
    assert expected == seen
    assert len({digest(c["events"][:-3]) for c in courses}) == len(courses)
    return dict(_score(probes, ["yes", "insufficient", "yes"] * len(courses)),
                legacy_recognized=0, linked=len(courses), old_cost=27*len(courses),
                correction_cost=3*len(courses), paid=30*len(courses), scratch_per_probe=3,
                phrases=len({c["events"][-2]["text"] for c in courses}),
                distinct_comparisons=len(seen))


def main(dest):
    if not __debug__:
        raise RuntimeError("run without -O")
    dest = Path(dest)
    dest.mkdir()
    pins = {}

    def archive(name, value):
        filename = f"lang-{name}.json.gz"
        pins[filename] = write_gz(dest / filename, encode(value))

    text = {d: _run(dialogue(d)) for d in DOMAINS}
    history = []
    for i in range(24):
        events = correction(i)
        history.append(dict(_run(events), legacy=_legacy(events[-2]["text"])))
    archive("text", text)
    archive("history", history)
    # Only now generate the structured channel and compare historical answers.
    typed = {d: _run(dialogue(d, True), True) for d in DOMAINS}
    archive("structured", typed)
    triples, summary = experiment()
    archive("triples", triples)
    save(dest / "lang-pins.json", pins)
    report = dict(domains={d: _development(text[d], typed[d]) for d in DOMAINS},
                  history=_history(history), triples=summary)
    print(save(dest / "lang-summary.json", report))


if __name__ == "__main__":
    main(*sys.argv[1:])
