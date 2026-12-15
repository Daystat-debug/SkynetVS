"""Post-registration diagnostic. No label file, no change to the locked reader."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine42
from check42 import verify
from journals42 import PROPERTIES, canonical, course, save
from reader42 import journal, predict, russian


def experiment(folder):
    events, speech = [json.loads((folder / (name + ".json")).read_bytes())
                      for name in ("journal", "russian")]
    pairs = Counter()
    cases = []
    for row, spoken in zip(events, speech, strict=True):
        if not row["events"] or row["events"][0]["kind"] != "correction":
            continue
        assert row["events"][0]["value"] == 3 and row["course"] == spoken["course"]
        visible = canonical([row, spoken])
        pairs[visible] += 1
        if pairs[visible] > 1:
            continue
        history = row["course"]["lessons"]
        wrong = history[2]
        facts = wrong["positive"][:2]
        x, y = [PROPERTIES.index(s.removeprefix("Папка Маяк ").removesuffix(".")) for s in facts]
        z = next(i for i in range(6) if i not in (x, y))
        revised = dict(course([(1 << x) | (1 << z)])["lessons"][0], period="p3")
        corrected = dict(row["course"], lessons=[*history, revised])
        book = engine42.train(corrected, "adaptive")
        assert book[:9] == engine42.train(row["course"], "adaptive")
        assert book[9]["session"]["cost"] == 3
        changes = []
        for at, given, supports in ((9, wrong, [[2]]), (10, wrong, []), (10, revised, [[9]])):
            q = dict(query="Папка Маяк — дублет?", context=given["positive"][:2], source="archive",
                     period="p3", at=at, withdraw=[2] if at == 10 else [], retract=[])
            answer = engine42.review(book, q)
            verify(engine42.project(book[:at]), engine42.interpret(q), answer)
            assert answer["supports"]["+"] == supports
            assert answer["memory"] is (True if supports else None)
            changes.append(dict(question=q, decision=answer["memory"], supports=supports))
        # Supply the corrected course with each announcement, without the future target.
        declaration = "Исправляю правило третьего урока. " + revised["text"]
        extended = dict(spoken["events"][0], text=declaration)
        signals = [predict(dict(row, course=corrected), journal),
                   predict(dict(spoken, course=corrected), russian),
                   predict(dict(spoken, course=corrected, events=[extended]), russian)]
        assert all(s["flag"] is None for s in signals)
        assert signals[2]["reason"] == "Не удалось разобрать сообщение регистратора."
        cases.append(dict(original=wrong["text"], correction=declaration, changes=changes,
                          cost=3, signals=signals, versions=[book[j]["version"] for j in (2, 9)]))
    assert len(cases) == len(pairs) == 24 and set(pairs.values()) == {2}
    return cases


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    save(Path(sys.argv[2]), experiment(Path(sys.argv[1])))
