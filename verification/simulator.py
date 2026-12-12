"""Process-local A controls only. Never imported by Desktop or included in its delivery."""
from copy import deepcopy

from skynet.effects import Workspace
from skynet.host import Host
from skynet.intents import Intent,interpret
from skynet.knowledge import APPS
from skynet.workspace import transition as reminders_transition


SKILLS = frozenset("""
OPEN_APP CLOSE_APP CLOSE_ACTIVE_WINDOW SET_VOLUME VOLUME_UP VOLUME_DOWN MUTE UNMUTE
MUSIC_PLAY MUSIC_PAUSE MUSIC_NEXT MUSIC_PREV MUSIC_RESTART CREATE_REMINDER CANCEL_REMINDER
DICTATION_MODE_ON DICTATION_MODE_OFF APPEND_DRAFT
""".split())
CONSENT = {"CLOSE_APP","CLOSE_ACTIVE_WINDOW","CREATE_REMINDER","CANCEL_REMINDER",
           "DICTATION_MODE_ON","APPEND_DRAFT"}


def transition(before,skill,value,now,op):
    if skill not in SKILLS:
        raise ValueError("outside_workspace")
    if skill in Workspace.skills:
        return reminders_transition(before,skill,value,now,op)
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


class SimulatedWorkspace(Workspace):
    skills = SKILLS
    consent = frozenset(CONSENT)
    transition = staticmethod(transition)


class ReplayPort:
    skills = reads = frozenset()
    generation = 0

    def attach(self,profile):
        self.language = self

    def uncertain(self):
        return ()

    def read(self,text,now):
        item = interpret(text)
        if item.skill=="CREATE_REMINDER":
            minutes,body = item.value.split(" ",1)
            return Intent(item.skill,f"@{now+int(minutes)*60} {body}")
        return item

    def suggestion(self,text):
        return None

    draft = suggestion


class ReplayHost(Host):
    workspace = SimulatedWorkspace

    def __init__(self,name,create=False,**options):
        super().__init__(name,create,platform=ReplayPort(),**options)

    def dictating(self):
        return self.world.snapshot()[2]["dictation"]
