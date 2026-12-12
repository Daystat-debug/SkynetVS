"""Local workspace transitions. These resources are never Windows desktop objects."""
from copy import deepcopy
from datetime import datetime
import re

SKILLS = frozenset({"CREATE_REMINDER","CANCEL_REMINDER"})


def empty():
    # Keep the inert fields consumed by readers of profile formats 2 and 3.
    return dict(level=50,muted=False,track=1,playing=False,restarts=0,windows=[],
                reminder=None,dictation=False,draft="")


def reminders(state):
    """Single-entry snapshots from earlier checkpoints remain readable without rewriting them."""
    if "reminders" in state:
        return state["reminders"]
    return [state["reminder"]] if state["reminder"] else []


def matching(state,query):
    """Match complete words in order, never a substring of a different word."""
    pattern = re.compile(r"(?<!\w)"+re.escape(query.phrase)+r"(?!\w)")
    matches = []
    for item in reminders(state):
        if query.day and datetime.fromtimestamp(item["deadline"]).date().isoformat()!=query.day:
            continue
        body = " ".join(item["body"].casefold().replace("ё","е").split())
        if not query.phrase or body==query.phrase or (not query.exact and pattern.search(body)):
            matches.append(item)
    return sorted(matches,key=lambda r:r["deadline"])


def select_reminder(state,selector):
    entries = reminders(state)
    if selector=="latest":
        entries = entries[-1:]
    elif selector.startswith("id:"):
        entries = [r for r in entries if r["id"]==selector[3:]]
    elif selector:
        raise ValueError("invalid_selector")
    if len(entries)!=1:
        raise ValueError("ambiguous_reminder" if entries else "no_reminder")
    return entries[0]


def set_reminders(state,items):
    state.pop("reminders",None)
    state["reminder"] = items[0] if len(items)==1 else None
    if len(items)>1:
        state["reminders"] = items


def transition(before,skill,value,now,op):
    if skill not in SKILLS:
        raise ValueError("outside_workspace")
    after = deepcopy(before)
    if skill=="CREATE_REMINDER":
        items = reminders(after)
        when,body = value.split(" ",1)
        deadline = int(when[1:]) if when.startswith("@") else now+int(when)*60
        if not now<deadline<=now+30*86400 or not 1<=len(body)<=120:
            raise ValueError("duration")
        if len(items)>=256:
            raise ValueError("reminder_limit")
        if any(r["deadline"]==deadline and r["body"]==body for r in items):
            raise ValueError("duplicate_reminder")
        set_reminders(after,[*items,dict(id=op,deadline=deadline,body=body)])
    elif skill=="CANCEL_REMINDER":
        target = select_reminder(before,value)
        set_reminders(after,[r for r in reminders(after) if r["id"]!=target["id"]])
    if before==after:
        raise ValueError("unchanged")
    return after
