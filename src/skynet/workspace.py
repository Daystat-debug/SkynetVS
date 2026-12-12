"""Local workspace transitions. These resources are never Windows desktop objects."""
from copy import deepcopy
from .knowledge import APPS

SKILLS = frozenset("""
OPEN_APP CLOSE_APP CLOSE_ACTIVE_WINDOW SET_VOLUME VOLUME_UP VOLUME_DOWN MUTE UNMUTE
MUSIC_PLAY MUSIC_PAUSE MUSIC_NEXT MUSIC_PREV MUSIC_RESTART CREATE_REMINDER CANCEL_REMINDER
DICTATION_MODE_ON DICTATION_MODE_OFF APPEND_DRAFT
""".split())
CONSENT = {"CLOSE_APP","CLOSE_ACTIVE_WINDOW","CREATE_REMINDER","CANCEL_REMINDER",
           "DICTATION_MODE_ON","APPEND_DRAFT"}


def empty():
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
    windows = after["windows"]
    if skill=="OPEN_APP":
        if value not in APPS.values() or value in windows:
            raise ValueError("not_openable")
        windows.append(value)
    elif skill in ("CLOSE_APP","CLOSE_ACTIVE_WINDOW"):
        if not windows or (skill=="CLOSE_APP" and value not in windows):
            raise ValueError("absent")
        windows.remove(value if skill=="CLOSE_APP" else windows[-1])
    elif skill=="SET_VOLUME":
        if not 0<=int(value)<=100:
            raise ValueError("level")
        after["level"] = int(value)
    elif skill in ("VOLUME_UP","VOLUME_DOWN"):
        after["level"] = min(100,max(0,before["level"]+(5 if skill=="VOLUME_UP" else -5)))
    elif skill in ("MUTE","UNMUTE"):
        after["muted"] = skill=="MUTE"
    elif skill in ("MUSIC_PLAY","MUSIC_PAUSE"):
        after["playing"] = skill=="MUSIC_PLAY"
    elif skill in ("MUSIC_NEXT","MUSIC_PREV"):
        after["track"] = 1+(before["track"]-1+(1 if skill=="MUSIC_NEXT" else -1))%3
    elif skill=="MUSIC_RESTART":
        after["restarts"] += 1
    elif skill=="CREATE_REMINDER":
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
    elif skill in ("DICTATION_MODE_ON","DICTATION_MODE_OFF"):
        after["dictation"] = skill=="DICTATION_MODE_ON"
    elif skill=="APPEND_DRAFT":
        if not before["dictation"] or not value.isprintable() or not 1<=len(value)<=256:
            raise ValueError("draft")
        after["draft"] = (before["draft"]+" "+value).strip()
        if len(after["draft"])>4096:
            raise ValueError("full")
    if before==after:
        raise ValueError("unchanged")
    return after
