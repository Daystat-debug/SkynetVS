"""Local workspace transitions. These resources are never Windows desktop objects."""
from copy import deepcopy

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


def select_reminder(state,selector):
    entries = reminders(state)
    if selector=="latest":
        entries = entries[-1:]
    elif selector.startswith("body:"):
        entries = [r for r in entries if r["body"]==selector[5:]]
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
