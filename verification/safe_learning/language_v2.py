"""Second, open regression version of the language experiment.

Keep v1 immutable for exact replay. Only a change of period is special:
reuse the one meaning that was actually selected and saved in its session.
"""
from dataclasses import replace
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import language as first
from language import PERIODS, REFUSED, _command, _probe, _Teacher
from language import acquire, cl, digest, readings


def _resolve(cmd, book, period, withdraw, retract, structured):
    selected = first._resolve(cmd, book, period, withdraw, retract, structured)
    if selected.action != "rescope":
        return selected
    session = book[selected.target-1]["session"]
    if not session["saved"] or not session["tree"]:
        return REFUSED
    if structured:
        return replace(selected, formula=[session["tree"]])
    text = session["source"]["quote"]
    for turn in session["history"]:
        if turn["question"]["kind"] == "clarify":
            text = turn["reply"]["value"]
            break
    if not text or readings(text) != [session["tree"]]:
        return REFUSED
    return replace(selected, formula=text)


def run(events, structured=False):
    """Run one course in order. Book indices are zero-based, spoken references one-based."""
    book, steps, sources = [], [], []
    withdraw, retract = [], []
    period = PERIODS[0]
    total = 0
    for event in events:
        cmd = _resolve(_command(event, structured), book, period, withdraw, retract, structured)
        origin = event.get("origin", "teacher")
        if cmd.action == "switch":
            period = cmd.destination
        elif cmd.action in ("replace", "rescope", "withdraw"):
            withdraw.append(cmd.target - 1)
        elif cmd.action == "retract":
            retract.append([cmd.target - 1, cmd.kind])
        index, cost = None, 0
        if cmd.action in ("learn", "replace", "rescope"):
            index = len(book)
            if index >= 16:
                raise ValueError("course size")
            teacher = _Teacher(cmd.formula, event)
            session = acquire(["class", index], teacher, "adaptive", structured)
            row = dict(session=session, pin=digest(session), source="class",
                       period=cmd.destination if cmd.action == "rescope" else period)
            book.append(dict(row, version=digest(row)))
            sources.append(origin)
            cost = session["cost"]
            total += cost

        scope = dict(at=len(book), source="class", period=period,
                     withdraw=withdraw.copy(), retract=retract.copy())
        rows = cl.project(book, structured)
        indices = cl.scope(rows, scope)
        status = cl.admit(rows, scope, indices)
        active = status["admitted"]
        origins = {str(i): sources[i] for i in active}
        corroboration = {str(i): sorted({sources[j] for j in active
                                         if rows[i]["tree"] == rows[j]["tree"]}) for i in active}
        answer = _probe(book, rows, scope, event, structured)
        steps.append(dict(action=cmd.action, target=cmd.target, kind=cmd.kind,
                          destination=cmd.destination if cmd.action == "rescope" else None,
                          period=period, origin=origin, index=index, cost=cost, total=total,
                          withdraw=scope["withdraw"], retract=scope["retract"],
                          admit=status, origins=origins, corroboration=corroboration, answer=answer))
    return dict(book=book, steps=steps)
