"""One owner-reviewed operation on one retained WinRT session. No media-key fallback."""
import asyncio
from contextlib import contextmanager
import threading
import time
from dataclasses import dataclass
from datetime import datetime,timezone

from .profile import check,token

ACTIONS = {
    "MUSIC_PLAY": ("is_play_enabled","try_play_async"),
    "MUSIC_PAUSE": ("is_pause_enabled","try_pause_async"),
    "MUSIC_NEXT": ("is_next_enabled","try_skip_next_async"),
    "MUSIC_PREV": ("is_previous_enabled","try_skip_previous_async"),
    "MUSIC_RESTART": ("is_playback_position_enabled","try_change_playback_position_async"),
}
TICKS = 10_000_000


def ticks(delta):
    return ((delta.days*86400+delta.seconds)*1_000_000+delta.microseconds)*10


@dataclass(frozen=True)
class Timeline:
    start: int
    end: int
    low: int
    high: int
    position: int
    updated: int

    @classmethod
    def read(cls,session):
        t = session.get_timeline_properties()
        stamp = ticks(t.last_updated_time-datetime(1970,1,1,tzinfo=timezone.utc))
        return cls(ticks(t.start_time),ticks(t.end_time),ticks(t.min_seek_time),
                   ticks(t.max_seek_time),ticks(t.position),stamp)

    def valid(self):
        return (self.updated>0 and 0<=self.start<self.end and self.low<=self.start<self.high
                and self.start<=self.position<=min(self.high,self.end))

    def ready(self,status):
        return (self.valid() and self.position-self.start>3*TICKS
                and (status=="Paused" or self.end-self.position>3*TICKS))

    def restarted(self,after,issued,checked):
        return (self.valid() and after.valid() and self.start==after.start and self.end==after.end
                and self.position-self.start>3*TICKS and after.updated>self.updated
                and issued<=after.updated<=checked
                and 0<=after.position-self.start<=3*TICKS and self.position-after.position>=TICKS)


@dataclass(frozen=True)
class Track:
    source: str
    title: str
    artist: str
    album: str
    number: int


@dataclass(frozen=True)
class Sample:
    track: Track
    status: str
    available: bool
    timeline: Timeline | None

    def require(self,skill):
        check(self.status in ("Playing","Paused"),"media_not_ready")
        check(skill!="MUSIC_PLAY" or self.status=="Paused","unchanged")
        check(skill!="MUSIC_PAUSE" or self.status=="Playing","unchanged")
        check(self.available,"media_unsupported")
        if skill=="MUSIC_RESTART":
            check(self.timeline.ready(self.status),"media_seek_unavailable")

    def confirms(self,skill,after,issued,checked):
        if self.track.source!=after.track.source or after.status not in ("Playing","Paused"):
            return False
        if skill in ("MUSIC_NEXT","MUSIC_PREV"):
            return (self.track.title!=after.track.title or
                    (self.track.number>0 and after.track.number>0 and self.track.number!=after.track.number))
        if self.track!=after.track:
            return False
        if skill=="MUSIC_RESTART":
            return self.status==after.status and self.timeline.restarted(after.timeline,issued,checked)
        return after.status=={"MUSIC_PLAY":"Playing","MUSIC_PAUSE":"Paused"}[skill]


def stamp():
    return ticks(datetime.now(timezone.utc)-datetime(1970,1,1,tzinfo=timezone.utc))


def run(task):
    async def bounded():
        return await asyncio.wait_for(task,timeout=3)
    return asyncio.run(bounded())


async def manager():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
    return await GlobalSystemMediaTransportControlsSessionManager.request_async()


@contextmanager
def apartment():
    from winrt.runtime import ApartmentType,init_apartment,uninit_apartment
    init_apartment(ApartmentType.MULTI_THREADED)
    try:
        yield
    finally:
        uninit_apartment()


class Lookup:
    """Read-only preparation. No broker, approval, profile or UI in the worker."""
    preparing = True
    media = True
    transfer = None

    def __init__(self,skill):
        self.skill = skill
        self.done = threading.Event()
        self.cancelled = threading.Event()
        self.deadline = time.monotonic()+7
        self.result = None
        self.error = "device_unavailable"
        self.initialized = False

    def start(self):
        threading.Thread(target=self.run,daemon=True).start()

    def run(self):
        try:
            with apartment():
                self.initialized = True
                if not self.cancelled.is_set():
                    self.result = MediaAction(self.skill)
        except ValueError as exc:
            self.error = str(exc)
        except Exception:
            self.result = None
        finally:
            self.done.set()

    def stop(self):
        self.cancelled.set()
        return True


class MediaAction:
    """Hold the selected object for the lifetime of this plan. Metadata alone is never authority."""

    def __init__(self,skill):
        self.skill = skill
        self.manager = run(manager())
        self.session = self.manager.get_current_session()
        check(self.session is not None,"media_session_unavailable")
        # Windows can expose a different wrapper through the list than through
        # get_current_session(). Pin the observed mode. Never downgrade later.
        members = list(self.manager.get_sessions())
        self.listed = any(s==self.session for s in members)
        self.before = run(self.sample())
        self.before.require(skill)
        self.ticket = token()
        self.latest = None
        self.sent = None
        self.accepted = False

    def current(self):
        if self.manager.get_current_session()!=self.session:
            return False
        members = list(self.manager.get_sessions())
        if self.listed:
            present = sum(s==self.session for s in members)==1
        else:
            # The list can veto an ambiguous source. It never supplies the target.
            present = (len(members)==1 and members[0].source_app_user_model_id==
                       self.session.source_app_user_model_id)
        return present and self.manager.get_current_session()==self.session

    async def sample(self):
        check(self.current(),"changed_session")
        session = self.session
        props = await session.try_get_media_properties_async()
        info = session.get_playback_info()
        track = Track(session.source_app_user_model_id,props.title,props.artist,props.album_title,props.track_number)
        check(all(type(s) is str and s.strip() and s.isprintable() and len(s)<=512
                  for s in (track.title,track.source)),"media_not_ready")
        timeline = Timeline.read(session) if self.skill=="MUSIC_RESTART" else None
        enabled = getattr(info.controls,ACTIONS[self.skill][0])
        check(self.current(),"changed_session")
        return Sample(track,info.playback_status.name.title(),enabled is True,timeline)

    def fresh(self):
        if self.sent is not None:
            return False
        now = run(self.sample())
        now.require(self.skill)
        if now.track!=self.before.track or now.status!=self.before.status:
            return False
        if self.skill=="MUSIC_RESTART":
            a,b = self.before.timeline,now.timeline
            if (a.start,a.end)!=(b.start,b.end) or b.updated<a.updated or b.position<a.position:
                return False
        self.latest = now
        return True

    def apply(self,claim=None):
        async def send():
            check(self.sent is None and self.latest and self.current(),"changed_session")
            point = self.latest
            args = ()
            if self.skill=="MUSIC_RESTART":
                args = (point.timeline.start,)
            # Resolve the method before the last cancellable point.
            action = getattr(self.session,ACTIONS[self.skill][1])
            if claim is not None and not claim():
                return
            self.sent = point
            self.issued = stamp()
            self.accepted = await action(*args) is True
            check(self.accepted,"media_refused")
        run(send())

    def verified(self):
        return self.accepted and self.sent.confirms(self.skill,run(self.sample()),self.issued,stamp())
