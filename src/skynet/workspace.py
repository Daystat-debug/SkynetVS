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
        if before["reminder"]:
            raise ValueError("existing_reminder")
        minutes,body = value.split(" ",1)
        if not 1<=int(minutes)<=9999 or not body:
            raise ValueError("duration")
        after["reminder"] = dict(id=op,deadline=now+int(minutes)*60,body=body)
    elif skill=="CANCEL_REMINDER":
        after["reminder"] = None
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
