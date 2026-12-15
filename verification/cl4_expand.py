"""Bounded refinement by a single signed property, with an explicit contrast."""
from cl4_dialogue import (assess, digest, facts, learn, observe, opposite, premises, question,
                          receive, respond, stop)


def extensions(base, sample):
    if not base["body"] or len(base["body"]) >= 4:
        return []
    roles = {v for a in base["body"] for v in a[2:]}
    additions = []
    for a in sample or []:
        if len(a) != 3 or a[1] == base["head"][1]:
            continue
        variable = "?" + a[2].split(":")[0]
        extra = [*a[:2], variable]
        if variable not in roles or extra in premises(base) or opposite(extra) in premises(base):
            continue
        if extra not in additions:
            additions.append(extra)
    return [dict(base, body=base["body"]+[a]) for a in sorted(additions)]


def acquire(event, lesson, mode="adaptive"):
    initial = []

    def teacher(q):
        reply = respond(q, lesson[q["kind"]])
        if mode == "full" and q["kind"] == "positive":
            # Enumerate before the first contrast or any diagnosis of failure.
            initial.extend(extensions(q["choices"], facts(reply["value"])))
        return reply

    state = learn(event, lesson["text"], teacher)
    if "probe" not in lesson or not state["saved"] or not state["tree"]["body"]:
        return state
    base = state["tree"]
    yes, no = state["yes"], state["no"]
    challenged = state["status"] == "counterexample"
    candidates = initial
    if mode == "adaptive" and challenged:
        candidates = extensions(base, yes)
    state["search"] = dict(initial=[base] + (candidates if mode == "full" else []),
                           original=base, challenged=challenged, alternatives=candidates)
    if not challenged or not candidates:
        return state
    search = state["search"]
    trials = [dict(tree=t, assessment=assess(t, yes, no)) for t in candidates]
    search["trials"] = trials
    remaining = [r for r in trials if r["assessment"] != "counterexample"]
    if len(remaining) > 1:
        q = question(state, "probe", "Покажите отказ при разных значениях спорных признаков.",
                     [r["tree"]["body"][-1] for r in remaining])
        sample = facts(receive(state, teacher(q)))
        for row in remaining:
            match = observe(row["tree"], sample, False)
            row["probe"] = match
        if not sample or any(not r["probe"] or 0 in r["probe"]["tests"] for r in remaining):
            return stop(state, "unresolved")
        remaining = [r for r in remaining if -1 in r["probe"]["tests"]]
    if len(remaining) != 1 or remaining[0]["assessment"] != "supported":
        return stop(state, "unresolved")
    chosen = remaining[0]["tree"]
    q = question(state, "approve", "Сохранить проверенное уточнение отдельно?", chosen)
    if receive(state, teacher(q)) is not True:
        return stop(state, "revision_declined")
    state.update(tree=chosen, usable=True)
    return stop(state, "revised")


def train(course, mode="adaptive"):
    book = []
    for i, lesson in enumerate(course["lessons"]):
        session = acquire([course["id"], i], lesson, mode)
        book.append(dict(session=session, pin=digest(session)))
    return book
