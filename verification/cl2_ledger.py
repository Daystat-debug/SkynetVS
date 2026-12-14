"""Event replay for confirmed synthetic relations. No profile or persistence API."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cl2_relation import confirmed,digest,holds,language


def replay(events):
    active,seen = {},set()
    for i,e in enumerate(events):
        if e["parent"]!=digest(events[:i]):
            raise ValueError("parent")
        op,teacher = e["op"],e["teacher"]
        old = None
        if op in ("replace","revoke"):
            old = active.pop(e["target"])
            if old["teacher"]!=teacher:
                raise ValueError("owner")
        if op=="revoke":
            if set(e)!={"parent","op","teacher","target"}:
                raise ValueError("fields")
            continue
        if op not in ("add","replace") or set(e)!=(
                {"parent","op","teacher","session"} | ({"target"} if old else set())):
            raise ValueError("operation")
        lesson = e["session"]
        rule = confirmed(lesson)
        origin = lesson["saved"]["origin"]
        context = origin["context"]
        source = (teacher,origin["episode"])
        if (not rule or teacher!=origin["teacher"] or source in seen
                or old and (context!=old["context"] or rule==old["rule"])):
            raise ValueError("lesson")
        seen.add(source)
        active[lesson["pin"]] = dict(context=context,teacher=teacher,rule=rule)
    return active


def inspect(item):
    events = item["events"]
    if item["pin"]!=digest(events):
        return dict(error="stale")
    if "change" in item:
        events = events+[item["change"]]
    try:
        active = replay(events)
    except (ValueError,KeyError,TypeError,IndexError):
        return dict(error="rejected")
    views = {}
    for ctx in item["contexts"]:
        sources = {i:r["rule"] for i,r in active.items() if r["context"]==ctx}
        rules = set(sources.values())
        state = "unique" if len(rules)==1 else "conflict" if rules else "missing"
        answers = [holds(next(iter(rules)),p) if state=="unique" else None for p in item["pairs"]]
        views[ctx] = dict(state=state,sources=sources,answers=answers)
    return dict(pin=digest(events),views=views)


if __name__=="__main__":
    language.serve(inspect)
