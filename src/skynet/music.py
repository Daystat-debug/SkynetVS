"""One owner-reviewed operation on one WinRT session. No media-key fallback."""
import asyncio
from dataclasses import dataclass
from datetime import datetime,timezone
import unicodedata

from .profile import check,token

ACTIONS = {
    "MUSIC_PLAY": ("is_play_enabled","try_play_async"),
    "MUSIC_PAUSE": ("is_pause_enabled","try_pause_async"),
    "MUSIC_NEXT": ("is_next_enabled","try_skip_next_async"),
    "MUSIC_PREV": ("is_previous_enabled","try_skip_previous_async"),
    "MUSIC_RESTART": ("is_playback_position_enabled","try_change_playback_position_async"),
}
MEDIA_TARGETS = frozenset({"strict","yandex_music","non_browser","browser"})
TICKS = 10_000_000


def _norm_source(source: str) -> tuple[str,str]:
    s = (source if type(source) is str else "").strip().casefold().replace("\\","/")
    leaf = s.rsplit("/",1)[-1]
    return s,leaf


def is_browser_source(source: str) -> bool:
    s,leaf = _norm_source(source)
    if not s:
        return False
    return (
        "yandexbrowser" in s
        or "ru.yandex.browser" in s
        or leaf=="browser.exe"
        or ("yandex" in s and "browser" in s)
        or "chrome" in s
        or "msedge" in s
        or "microsoftedge" in s
        or "firefox" in s
        or "308046b0af4a39cb" in s
        or "opera" in s
        or "brave" in s
        or "vivaldi" in s
        or "waterfox" in s
        or "librewolf" in s
        or leaf in ("arc.exe","zen.exe")
    )


def is_yandex_music_source(source: str) -> bool:
    if is_browser_source(source):
        return False
    s,_ = _norm_source(source)
    if not s:
        return False
    return (
        "ru.yandex.desktop.music" in s
        or "yandex.music" in s
        or "yandexmusic" in s
        or "ru.yandex.music" in s
        or "яндекс музыка" in s
        or "яндекс.музыка" in s
        or ("yandex" in s and "music" in s)
        or ("яндекс" in s and "музык" in s)
    )


def matches_media_target(source: str,target: str) -> bool:
    if target=="browser":
        return is_browser_source(source)
    if target=="yandex_music":
        return is_yandex_music_source(source)
    if target=="non_browser":
        s,_ = _norm_source(source)
        return bool(s) and not is_browser_source(source)
    return False


def _clean_meta(value) -> str:
    if type(value) is not str:
        return ""
    cleaned = "".join(" " if unicodedata.category(ch) in ("Cc","Cf") else ch for ch in value)
    return " ".join(cleaned.split())


def _unavailable_code(target: str) -> str:
    if target=="yandex_music":
        return "yandex_music_unavailable"
    if target=="browser":
        return "browser_media_unavailable"
    return "media_session_unavailable"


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

    def require(self,skill,*,strict=True):
        check(self.status in ("Playing","Paused"),"media_not_ready")
        check(skill!="MUSIC_PLAY" or self.status=="Paused","unchanged")
        check(skill!="MUSIC_PAUSE" or self.status=="Playing","unchanged")
        check(self.available,"media_unsupported")
        if skill=="MUSIC_RESTART":
            if strict:
                check(self.timeline.ready(self.status),"media_seek_unavailable")
            else:
                t = self.timeline
                ok = (t is not None and 0<=t.start<t.end and t.start<=t.position<=t.end
                      and (t.high<=t.low or (t.low<=t.start<t.high and t.position<=t.high))
                      and t.position-t.start>3*TICKS
                      and (self.status=="Paused" or t.end-t.position>3*TICKS))
                check(ok,"media_seek_unavailable")

    def confirms(self,skill,after,issued,checked,*,strict=True):
        if self.track.source!=after.track.source or after.status not in ("Playing","Paused"):
            return False
        if not strict:
            if skill in ("MUSIC_NEXT","MUSIC_PREV"):
                return ((self.track.title,self.track.artist,self.track.album,self.track.number)!=
                        (after.track.title,after.track.artist,after.track.album,after.track.number))
            if skill=="MUSIC_RESTART":
                if (self.track!=after.track or self.status!=after.status
                        or self.timeline is None or after.timeline is None):
                    return False
                at = after.timeline
                if not (0<=at.start<at.end and at.start<=at.position<=at.end):
                    return False
                pos = at.position-at.start
                return (0<=pos<=5*TICKS
                        and (self.timeline.position-at.position>=TICKS or pos<=2*TICKS))
            return after.status=={"MUSIC_PLAY":"Playing","MUSIC_PAUSE":"Paused"}[skill]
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


class MediaAction:
    """Strict mode holds one session; ergonomic targets re-bind fresh wrappers per apartment."""

    def __init__(self,skill,*,target="strict"):
        check(target in MEDIA_TARGETS,"media_target")
        self.skill = skill
        self.target = target
        self.ticket = token()
        self.latest = None
        self.sent = None
        self.after = None
        self.accepted = False
        self.pinned_source = None
        self._sibling_tracks = frozenset()
        if target=="strict":
            self.manager = run(manager())
            self.session = self.manager.get_current_session()
            check(self.session is not None,"media_session_unavailable")
            # Windows can expose a different wrapper through the list than through
            # get_current_session(). Pin the observed mode. Never downgrade later.
            members = list(self.manager.get_sessions())
            self.listed = any(s==self.session for s in members)
            self.before = run(self.sample())
            self.before.require(skill)
            return
        self.manager = None
        self.session = None
        self.listed = False
        chosen,siblings = run(self._select_target_sample())
        self.before = chosen
        self.pinned_source = chosen.track.source
        self._sibling_tracks = siblings
        self.before.require(skill,strict=False)

    async def _read_relaxed_sample(self,session):
        source = getattr(session,"source_app_user_model_id",None)
        if type(source) is not str or not source.strip() or len(source)>512:
            return None
        props = await session.try_get_media_properties_async()
        info = session.get_playback_info()
        title = _clean_meta(getattr(props,"title",""))
        artist = _clean_meta(getattr(props,"artist",""))
        album = _clean_meta(getattr(props,"album_title",""))
        raw_num = getattr(props,"track_number",0)
        number = raw_num if type(raw_num) is int else 0
        if not title or len(title)>512:
            return None
        track = Track(source,title,artist,album,number)
        timeline = Timeline.read(session) if self.skill=="MUSIC_RESTART" else None
        enabled = getattr(info.controls,ACTIONS[self.skill][0],False)
        status = info.playback_status.name.title()
        return Sample(track,status,enabled is True,timeline)

    async def _query_target_sessions(self,*,pinned_only=False):
        mgr = await manager()
        cur = mgr.get_current_session()
        cur_source = getattr(cur,"source_app_user_model_id",None) if cur is not None else None
        raw = list(mgr.get_sessions() or ())
        if cur is not None:
            raw.append(cur)
        matched_any = False
        entries = []
        seen = set()
        for sess in raw:
            if sess is None:
                continue
            src = getattr(sess,"source_app_user_model_id",None)
            if type(src) is not str or not matches_media_target(src,self.target):
                continue
            if pinned_only and src!=self.pinned_source:
                continue
            matched_any = True
            try:
                sample = await self._read_relaxed_sample(sess)
            except Exception:
                continue
            if sample is None:
                continue
            dedup_key = (sample.track,sample.status,sample.available,sample.timeline)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            entries.append((sess,sample))
        return matched_any,entries,cur_source

    def _candidate_rank(self,sample,cur_source,idx):
        is_cur = 1 if sample.track.source==cur_source else 0
        is_ym = 1 if is_yandex_music_source(sample.track.source) else 0
        if self.skill=="MUSIC_PLAY":
            return (
                1 if (sample.status=="Paused" and sample.available) else 0,
                1 if sample.status=="Paused" else 0,
                is_ym,
                is_cur,
                1 if sample.available else 0,
                -idx,
            )
        if self.skill=="MUSIC_PAUSE":
            return (
                1 if (sample.status=="Playing" and sample.available) else 0,
                1 if sample.status=="Playing" else 0,
                is_cur,
                is_ym,
                1 if sample.available else 0,
                -idx,
            )
        restart_ok = 1
        if self.skill=="MUSIC_RESTART":
            t = sample.timeline
            restart_ok = int(
                t is not None and 0<=t.start<t.end and t.start<=t.position<=t.end
                and t.position-t.start>3*TICKS
                and (sample.status=="Paused" or t.end-t.position>3*TICKS)
            )
        return (
            1 if (sample.status=="Playing" and sample.available and restart_ok) else 0,
            1 if (sample.status=="Paused" and sample.available and restart_ok) else 0,
            1 if (sample.status=="Playing" and sample.available) else 0,
            1 if (sample.status=="Paused" and sample.available) else 0,
            is_cur,
            is_ym,
            -idx,
        )

    async def _select_target_sample(self):
        matched_any,entries,cur_source = await self._query_target_sessions()
        check(matched_any,_unavailable_code(self.target))
        ready = [(sess,s) for sess,s in entries if s.status in ("Playing","Paused")]
        check(bool(ready),"media_not_ready")
        _,best = max(
            enumerate(ready),
            key=lambda pair: self._candidate_rank(pair[1][1],cur_source,pair[0]),
        )[1]
        siblings = frozenset(
            s.track for _,s in ready if s.track.source==best.track.source and s.track!=best.track
        )
        return best,siblings

    def _matches_before(self,sample):
        if sample.track!=self.before.track or sample.status!=self.before.status:
            return False
        if self.skill=="MUSIC_RESTART":
            a,b = self.before.timeline,sample.timeline
            if (a is None or b is None or (a.start,a.end)!=(b.start,b.end)
                    or b.updated<a.updated or b.position<a.position):
                return False
        return True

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
        if self.target=="strict":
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

        async def check_live():
            _,entries,_ = await self._query_target_sessions(pinned_only=True)
            for _,s in entries:
                if self._matches_before(s):
                    return s
            return None

        now = run(check_live())
        if now is None:
            return False
        now.require(self.skill,strict=False)
        self.latest = now
        return True

    def apply(self,claim=None):
        if self.target=="strict":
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
            return

        async def send_relaxed():
            check(self.sent is None and self.latest is not None,"changed_session")
            _,entries,_ = await self._query_target_sessions(pinned_only=True)
            chosen = None
            for sess,s in entries:
                if self._matches_before(s):
                    chosen = (sess,s)
                    break
            check(chosen is not None,"changed_session")
            live_session,point = chosen
            point.require(self.skill,strict=False)
            self._sibling_tracks = frozenset(
                s.track for _,s in entries if s.track!=point.track
            )
            args = (point.timeline.start,) if self.skill=="MUSIC_RESTART" else ()
            # Resolve the method on the fresh apartment wrapper before claim().
            action = getattr(live_session,ACTIONS[self.skill][1])
            if claim is not None and not claim():
                return
            self.sent = point
            self.issued = stamp()
            self.accepted = await action(*args) is True
            check(self.accepted,"media_refused")
        run(send_relaxed())

    def verified(self):
        if not self.accepted:
            return False
        if self.target=="strict":
            after = run(self.sample())
            if self.sent.confirms(self.skill,after,self.issued,stamp()):
                self.after = after
                return True
            return False

        async def check_after():
            _,entries,_ = await self._query_target_sessions(pinned_only=True)
            return [s for _,s in entries]

        try:
            samples = run(check_after())
        except Exception:
            return False
        now_stamp = stamp()
        if self.skill in ("MUSIC_PLAY","MUSIC_PAUSE"):
            same_track = [s for s in samples if s.track==self.sent.track]
            pool = same_track if same_track else [s for s in samples if s.track not in self._sibling_tracks]
        elif self.skill in ("MUSIC_NEXT","MUSIC_PREV"):
            pool = [s for s in samples if s.track not in self._sibling_tracks]
        else:
            pool = samples
        for after in pool:
            if self.sent.confirms(self.skill,after,self.issued,now_stamp,strict=False):
                self.after = after
                return True
        return False
