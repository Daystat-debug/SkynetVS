"""Separate acquisition mistakes from interpretation and consent."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cognitive_trials import batch, require, save
from cl4_read_trials import LANGUAGE
from cl4_dialogue import active, parse, question, receive, record, respond
from cl4_lessons import cases


def controls():
    def fact(t, witness):
        return dict(text=t, clarify=None, positive=[witness], negative=[], consent=True)

    a = record("first", fact("Папка Ива сухая.", "Папка Ива суха."))
    b = record("other", fact("Папка Ива не сухая.", "Папка Ива не суха."))
    versions = [a, b]
    steps = []
    for order in (versions, versions[::-1]):
        usable, conflicts = active(order)
        restored, after = active(order, [b["pin"]])
        require(not usable and len(conflicts) == 2 and list(restored) == [a["pin"]] and not after)
        steps.append(dict(conflicts=conflicts, restored=restored))
    changed = deepcopy(a)
    changed["session"]["tree"]["head"][1] = "болен"
    state = dict(episode="test", cost=0, history=[])
    q = question(state, "consent", "Сохранить?", a["session"]["tree"])
    msg = respond(q, True)
    failed = []
    for name, run in (("session", lambda: active([changed])),
                      ("duplicate", lambda: active([a, a])),
                      ("proposal", lambda: receive(state, dict(msg, proposal=b["pin"]))),
                      ("ticket", lambda: receive(state, dict(msg, ticket="other"))),
                      ("replay", lambda: receive(state, msg))):
        if name == "replay":
            require(receive(state, msg) is True)
            question(state, "positive", "Какое наблюдение?", a["session"]["tree"])
        try:
            run()
        except ValueError:
            failed.append(name)
    require(len(failed) == 5 and not parse("Папка А — «тёплая».", False))
    return dict(versions=versions, steps=steps, failed=failed, reserved="тёплая")


def main():
    items = cases()
    runs = [dict(lesson=x[k], event=str(i), structured=k == "structured")
            for i, x in enumerate(items) for k in ("input", "structured")]
    results = iter(batch("cl4_dialogue.py", runs))
    rows = []
    summary = dict(total=len(items), exact=0, oracle=0, wrong_admit=0, consent_wrong=0,
                   questions=0, oracle_questions=0, missed=0, usable=0)
    for x in items:
        s, o = next(results), next(results)
        e = x["expected"]
        rows.append(dict(**x, session=s, reference=o))
        summary["exact"] += all(s[k] == v for k, v in e.items())
        summary["oracle"] += all(o[k] == v for k, v in e.items())
        summary["questions"] += s["cost"]
        summary["oracle_questions"] += o["cost"]
        summary["consent_wrong"] += s["saved"] and not e["usable"]
        summary["wrong_admit"] += s["usable"] and (not e["usable"] or s["tree"] != e["tree"])
        summary["missed"] += e["usable"] and not s["usable"]
        summary["usable"] += e["usable"]
    save("v4-2", LANGUAGE + ["cl4_dialogue.py", "cl4_dialogue_trials.py", "cl4_lessons.py",
                             "cl4_read_trials.py", "cognitive_trials.py"],
         dict(rows=rows, controls=controls(), summary=summary))


if __name__ == "__main__":
    main()
