"""Passive voice indication. No Qt, device, recognition or action dependencies."""
from dataclasses import dataclass
from enum import StrEnum,auto


class Core(StrEnum):
    IDLE = auto()
    STANDBY = auto()
    WAKING = auto()
    RECEIVING = auto()
    PROCESSING = auto()
    SPEAKING = auto()
    CONFIRMING = auto()
    STOPPING = auto()
    ERROR = auto()


class Mic(StrEnum):
    OFF = auto()
    OPENING = auto()
    ADDRESS = auto()
    COMMAND = auto()
    INTERRUPT = auto()
    REVOKING = auto()
    CLOSING = auto()
    ERROR = auto()
    UNKNOWN = auto()


@dataclass(frozen=True)
class VoiceState:
    core: Core
    mic: Mic
    input_release_unconfirmed: bool = False


@dataclass
class Activity:
    """One run only. Input and output each have a single writer."""
    mic: Mic = Mic.OFF
    playing: bool = False
    failed: bool = False
    ack: bool = False


def snapshot(run,*,active,standby,waking,confirming,uncertain):
    """Sample current facts, including revocation while start or close is blocked."""
    a = run.activity if run else None
    mic = a.mic if a else Mic.OFF
    stopping = active and run.is_set()
    if active and mic in (Mic.OPENING,Mic.ADDRESS,Mic.COMMAND,Mic.INTERRUPT,Mic.CLOSING):
        reader = run.monitor or run
        if stopping or reader.is_set() or reader.retire_input:
            mic = Mic.REVOKING
    if confirming:
        core = Core.CONFIRMING
    elif (a and a.failed) or mic in (Mic.ERROR,Mic.UNKNOWN) or (uncertain and not active):
        core = Core.ERROR
    elif stopping:
        core = Core.STOPPING
    elif active and a.playing:
        core = Core.SPEAKING
    elif mic==Mic.COMMAND:
        core = Core.RECEIVING
    elif mic==Mic.ADDRESS:
        core = Core.STANDBY
    elif active:
        core = Core.WAKING if a.ack else Core.PROCESSING
    elif waking:
        core = Core.WAKING
    else:
        core = Core.STANDBY if standby else Core.IDLE
    # A new output or successful close on another handle cannot clear an old fault.
    if uncertain and mic in (Mic.OFF,Mic.ERROR):
        mic = Mic.UNKNOWN
    # A failed close is visible even before Qt records it for subsequent runs.
    return VoiceState(core,mic,input_release_unconfirmed=uncertain or mic==Mic.UNKNOWN)
