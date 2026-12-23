"""One owner-reviewed operation on one WinRT session. No media-key fallback."""
import asyncio
from dataclasses import dataclass
from datetime import datetime,timezone
import os
from pathlib import Path
import subprocess
import time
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
_YANDEX_MUSIC_AUMID = "ru.yandex.desktop.music"
_YANDEX_LAUNCH_WAIT_S = 8.0
_YANDEX_LAUNCH_POLL_S = 0.25
_YANDEX_WINDOW_PLAY_DELAY_S = 3.2
_RELAXED_STEP_SETTLE_S = 0.16
_PREV_SAME_TRACK_GRACE_S = 0.45
_WM_KEYDOWN = 0x0100
_WM_KEYUP = 0x0101
_WM_CHAR = 0x0102
_VK_KEY_K = 0x4B
_SCAN_KEY_K = 0x25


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


def _yandex_aumid_installed() -> str | None:
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root,r"Software\Classes\AppUserModelId\ru.yandex.desktop.music"):
                    return _YANDEX_MUSIC_AUMID
            except OSError:
                pass
    except Exception:
        pass
    try:
        from comtypes.client import CreateObject
        shell = CreateObject("Shell.Application",dynamic=True)
        folder = shell.NameSpace("shell:AppsFolder")
        if folder is not None:
            for item in folder.Items():
                try:
                    path = str(getattr(item,"Path","") or "")
                    if path.casefold()==_YANDEX_MUSIC_AUMID:
                        return _YANDEX_MUSIC_AUMID
                except Exception:
                    continue
    except Exception:
        pass
    return None


def find_yandex_music_launcher() -> tuple[str,str] | None:
    """Locate desktop Yandex Music installation (EXE, Start Menu shortcut, or AppsFolder AUMID)."""
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        ym_dir = Path(local_app)/"Programs"/"YandexMusic"
        for exe_name in ("Яндекс Музыка.exe","YandexMusic.exe"):
            cand = ym_dir/exe_name
            try:
                if cand.is_file() and not cand.is_symlink():
                    return ("exe",str(cand))
            except OSError:
                continue
    start_roots = []
    for env_key in ("APPDATA","PROGRAMDATA"):
        raw = os.environ.get(env_key)
        if raw:
            start_roots.append(Path(raw)/"Microsoft"/"Windows"/"Start Menu"/"Programs")
    for root in start_roots:
        try:
            if not root.is_dir():
                continue
        except OSError:
            continue
        direct_candidates = [
            root/"Яндекс Музыка.lnk",
            root/"Yandex Music.lnk",
            root/"YandexMusic.lnk",
            root/"Яндекс Музыка"/"Яндекс Музыка.lnk",
            root/"YandexMusic"/"Яндекс Музыка.lnk",
            root/"YandexMusic"/"Yandex Music.lnk",
        ]
        for lnk in direct_candidates:
            try:
                if lnk.is_file() and not lnk.is_symlink():
                    return ("shortcut",str(lnk))
            except OSError:
                continue
        try:
            for entry in root.iterdir():
                name_cf = entry.name.casefold()
                if entry.is_file() and entry.suffix.casefold()==".lnk" and (
                    ("яндекс" in name_cf and "музык" in name_cf) or ("yandex" in name_cf and "music" in name_cf)
                ):
                    return ("shortcut",str(entry))
        except OSError:
            continue
    aumid = _yandex_aumid_installed()
    if aumid:
        return ("aumid",aumid)
    return None


def _launch_yandex_music(launcher: tuple[str,str]) -> None:
    kind,target = launcher
    if kind=="exe":
        base_flags = (
            getattr(subprocess,"DETACHED_PROCESS",0x00000008)
            | getattr(subprocess,"CREATE_NEW_PROCESS_GROUP",0x00000200)
        )
        breakaway_flags = base_flags | getattr(subprocess,"CREATE_BREAKAWAY_FROM_JOB",0x01000000)
        try:
            subprocess.Popen([target],close_fds=True,creationflags=breakaway_flags)
        except (PermissionError,OSError):
            subprocess.Popen([target],close_fds=True,creationflags=base_flags)
    elif kind=="shortcut":
        os.startfile(target)
    elif kind=="aumid":
        try:
            from . import applications
            mgr = applications.activation_manager()
            mgr.ActivateApplication(target,"",0)
        except Exception:
            os.startfile(f"shell:AppsFolder\\{target}")
    else:
        raise ValueError("yandex_music_unavailable")


def _find_yandex_music_windows() -> list:
    from . import win32 as win
    found = []
    try:
        for w_item in win.windows():
            exe = str(w_item[4] if len(w_item)>4 else "").casefold()
            if is_browser_source(exe):
                continue
            if is_yandex_music_source(exe):
                found.append(w_item)
                continue
            try:
                title = str(win.title(w_item[0]) or "")
            except Exception:
                title = ""
            if is_yandex_music_source(title):
                found.append(w_item)
    except Exception:
        return []
    return found


def _find_yandex_render_hwnd(top_hwnd: int) -> int:
    """Locate the Electron Chrome_RenderWidgetHostHWND child window if present."""
    from . import win32 as win
    render_hwnd = [top_hwnd]
    try:
        @win.callback
        def _on_child(child_hwnd, _):
            buf = win.c.create_unicode_buffer(128)
            if win.u.GetClassNameW(win.PTR(child_hwnd), buf, len(buf)) and buf.value == "Chrome_RenderWidgetHostHWND":
                render_hwnd[0] = child_hwnd
                return False
            return True

        win.u.EnumChildWindows(win.PTR(top_hwnd), _on_child, win.w.LPARAM(0))
    except Exception:
        pass
    return render_hwnd[0]


def _send_play_to_yandex_music_window() -> bool:
    """Send targeted Play hotkey strictly to the titled Yandex Music Electron renderer HWND.

    Avoids WM_APPCOMMAND because DefWindowProc forwards unhandled WM_APPCOMMAND to HSHELL_APPCOMMAND,
    which would toggle unrelated background media sessions.
    """
    from . import win32 as win
    wins = _find_yandex_music_windows()
    if not wins:
        return False
    titled = []
    for w_item in wins:
        try:
            if str(win.title(w_item[0]) or "").strip():
                titled.append(w_item)
        except Exception:
            continue
    if not titled:
        return False
    target_hwnd = _find_yandex_render_hwnd(titled[0][0])
    ptr = win.PTR(target_hwnd)
    down = bool(win.u.PostMessageW(ptr, _WM_KEYDOWN, win.w.WPARAM(_VK_KEY_K), win.w.LPARAM((_SCAN_KEY_K << 16) | 1)))
    win.u.PostMessageW(ptr, _WM_CHAR, win.w.WPARAM(ord("k")), win.w.LPARAM((_SCAN_KEY_K << 16) | 1))
    up = bool(win.u.PostMessageW(ptr, _WM_KEYUP, win.w.WPARAM(_VK_KEY_K), win.w.LPARAM(0xC0000001 | (_SCAN_KEY_K << 16))))
    return down and up


def ticks(delta):
    return ((delta.days*86400+delta.seconds)*1_000_000+delta.microseconds)*10


def _effective_timeline_position(t: "Timeline",status: str,now_ticks: int | None=None) -> int:
    if status=="Playing" and t.updated>0:
        now_t = stamp() if now_ticks is None else now_ticks
        elapsed = now_t-t.updated
        if 0<elapsed<=12*3600*TICKS:
            pos = t.position+elapsed
            if t.end>t.start:
                return min(t.end,max(t.start,pos))
            return pos
    return t.position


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
                if t is None or t.end<=t.start:
                    ok = bool(self.available)
                else:
                    eff_pos = _effective_timeline_position(t,self.status)
                    ok = (0<=t.start<t.end and t.start<=t.position<=t.end
                          and (t.high<=t.low or (t.low<=t.start<t.high and t.position<=t.high))
                          and eff_pos-t.start>3*TICKS)
                check(ok,"media_seek_unavailable")

    def confirms(self,skill,after,issued,checked,*,strict=True):
        if self.track.source!=after.track.source or after.status not in ("Playing","Paused"):
            return False
        if not strict:
            if skill in ("MUSIC_NEXT","MUSIC_PREV"):
                return ((self.track.title,self.track.artist,self.track.album,self.track.number)!=
                        (after.track.title,after.track.artist,after.track.album,after.track.number))
            if skill=="MUSIC_RESTART":
                if (self.track!=after.track
                        or (self.status!=after.status and after.status!="Playing")
                        or after.timeline is None):
                    return False
                at = after.timeline
                if at.end<=at.start:
                    eff_after = _effective_timeline_position(at,after.status,checked)
                    return (
                        at.updated>=issued-TICKS
                        or (
                            0<=eff_after<=5*TICKS
                            and at.updated>0
                            and (self.timeline is None or at.updated>self.timeline.updated)
                        )
                    )
                if not (0<=at.start<at.end and at.start<=at.position<=at.end):
                    return False
                eff_after = _effective_timeline_position(at,after.status,checked)
                pos = eff_after-at.start
                if not (0<=pos<=5*TICKS):
                    return False
                if self.timeline is None or self.timeline.end<=self.timeline.start:
                    return True
                eff_before = _effective_timeline_position(self.timeline,self.status,issued)
                return (eff_before-eff_after>=TICKS or pos<=2*TICKS)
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


def run(task,*,timeout=3):
    async def bounded():
        return await asyncio.wait_for(task,timeout=timeout)
    return asyncio.run(bounded())


async def manager():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
    return await GlobalSystemMediaTransportControlsSessionManager.request_async()


class MediaAction:
    """Strict mode holds one session; ergonomic targets re-bind fresh wrappers per apartment."""

    def __init__(self,skill,*,target="strict",allow_launch=False):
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
        self.launch_mode = False
        self.launcher = None
        self._sent_mono = 0.0
        self._last_verify_play_mono = 0.0
        self._last_verify_win_mono = 0.0
        self._verify_window_play_count = 0
        self._prev_sent_count = 0
        self._restart_via_prev = False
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
        try:
            chosen,siblings = run(self._select_target_sample())
        except ValueError as exc:
            if (allow_launch and skill=="MUSIC_PLAY" and target=="yandex_music"
                    and str(exc)=="yandex_music_unavailable"):
                launcher = find_yandex_music_launcher()
                if launcher is not None:
                    self.launch_mode = True
                    self.launcher = launcher
                    self.pinned_source = _YANDEX_MUSIC_AUMID
                    self.before = Sample(
                        Track(_YANDEX_MUSIC_AUMID,"Яндекс Музыка","","",0),
                        "Paused",
                        True,
                        None,
                    )
                    return
            raise
        self.before = chosen
        self.pinned_source = chosen.track.source
        self._sibling_tracks = siblings
        self.before.require(skill,strict=False)

    async def _read_relaxed_sample(self,session,*,allow_empty_title=False):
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
        if not title:
            if allow_empty_title:
                title = "Яндекс Музыка"
            else:
                return None
        if len(title)>512:
            return None
        track = Track(source,title,artist,album,number)
        timeline = None
        if self.skill in ("MUSIC_RESTART","MUSIC_PREV"):
            try:
                timeline = Timeline.read(session)
            except Exception:
                timeline = None
        status = info.playback_status.name.title()
        enabled = getattr(info.controls,ACTIONS[self.skill][0],False) is True
        if self.skill=="MUSIC_RESTART" and not enabled:
            prev_enabled = getattr(info.controls,"is_previous_enabled",False) is True
            if prev_enabled:
                if timeline is None or timeline.end<=timeline.start:
                    enabled = True
                elif 0<=timeline.start<timeline.end:
                    eff_pos = _effective_timeline_position(timeline,status)
                    if eff_pos-timeline.start>3*TICKS:
                        enabled = True
        return Sample(track,status,enabled,timeline)

    async def _query_target_sessions(self,*,pinned_only=False,allow_empty_title=False):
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
                sample = await self._read_relaxed_sample(sess,allow_empty_title=allow_empty_title)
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
            if t is None or t.end<=t.start:
                restart_ok = int(bool(sample.available))
            else:
                eff_pos = _effective_timeline_position(t,sample.status)
                restart_ok = int(
                    0<=t.start<t.end and t.start<=t.position<=t.end
                    and eff_pos-t.start>3*TICKS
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
            if a is None and b is None:
                return True
            if a is None or b is None:
                return False
            if a.end<=a.start and b.end<=b.start:
                return b.updated>=a.updated
            if (a.start,a.end)!=(b.start,b.end) or b.updated<a.updated:
                return False
            now_t = stamp()
            eff_a = _effective_timeline_position(a,self.before.status,now_t)
            eff_b = _effective_timeline_position(b,sample.status,now_t)
            if eff_b+TICKS<eff_a and b.position<a.position:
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
        if self.launch_mode:
            if self.launcher is None:
                return False
            self.latest = self.before
            return True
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

        if self.launch_mode:
            async def launch_and_play():
                check(self.sent is None and self.launcher is not None,"changed_session")
                if claim is not None and not claim():
                    return
                self.sent = self.before
                self.issued = stamp()
                self._sent_mono = time.monotonic()
                _launch_yandex_music(self.launcher)
                launch_budget = min(8.5,max(0.2,float(_YANDEX_LAUNCH_WAIT_S)))
                deadline = self._sent_mono+launch_budget
                window_play_sent = False
                play_attempted = False
                last_smtc_play_mono = 0.0
                last_win_play_mono = 0.0
                while time.monotonic()<deadline:
                    try:
                        _,entries,_ = await self._query_target_sessions(pinned_only=False,allow_empty_title=True)
                    except Exception:
                        entries = []
                    for sess,s in entries:
                        if s.status=="Playing":
                            self.pinned_source = s.track.source
                            self.after = s
                            self.accepted = True
                            return
                    now_m = time.monotonic()
                    played_smtc = False
                    if now_m-last_smtc_play_mono>=0.7:
                        for sess,s in entries:
                            if s.available and s.status in ("Paused","Stopped","Opened","Closed"):
                                last_smtc_play_mono = now_m
                                try:
                                    ok = await sess.try_play_async() is True
                                except Exception:
                                    ok = False
                                if ok:
                                    self.pinned_source = s.track.source
                                    self.accepted = True
                                    played_smtc = True
                                    play_attempted = True
                                    break
                    if played_smtc:
                        await asyncio.sleep(min(0.25,max(0.02,float(_YANDEX_LAUNCH_POLL_S))))
                        try:
                            _,entries2,_ = await self._query_target_sessions(pinned_only=False,allow_empty_title=True)
                        except Exception:
                            entries2 = []
                        for _,s2 in entries2:
                            if s2.status=="Playing":
                                self.pinned_source = s2.track.source
                                self.after = s2
                                return
                        continue
                    elapsed = time.monotonic()-self._sent_mono
                    if (
                        (not window_play_sent or time.monotonic()-last_win_play_mono>=3.0)
                        and elapsed>=float(_YANDEX_WINDOW_PLAY_DELAY_S)
                    ):
                        if _send_play_to_yandex_music_window():
                            window_play_sent = True
                            last_win_play_mono = time.monotonic()
                            self._last_verify_win_mono = last_win_play_mono
                            self.accepted = True
                    rem = deadline-time.monotonic()
                    if rem<=0.0:
                        break
                    await asyncio.sleep(max(0.01,min(float(_YANDEX_LAUNCH_POLL_S),rem)))
                if not self.accepted and not play_attempted:
                    if _send_play_to_yandex_music_window():
                        window_play_sent = True
                        self._last_verify_win_mono = time.monotonic()
                        self.accepted = True
                    elif _find_yandex_music_windows():
                        self.accepted = True
                    check(self.accepted or window_play_sent,"media_refused")
            run(launch_and_play(),timeout=min(9.0,max(5.0,float(_YANDEX_LAUNCH_WAIT_S)+0.8)))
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
            if self.skill=="MUSIC_RESTART":
                live_info = live_session.get_playback_info()
                seek_enabled = getattr(live_info.controls,"is_playback_position_enabled",False) is True
                prev_enabled = getattr(live_info.controls,"is_previous_enabled",False) is True
                pt = point.timeline
                no_duration = (pt is None or pt.end<=pt.start)
                eff_pos = _effective_timeline_position(pt,point.status) if pt is not None else 0
                pos_gt_3s = no_duration or (pt is not None and eff_pos-pt.start>3*TICKS)
                check(seek_enabled or (prev_enabled and pos_gt_3s),"media_unsupported")
                if claim is not None and not claim():
                    return
                self.sent = point
                self.issued = stamp()
                self._sent_mono = time.monotonic()
                ok = False
                need_prev_fallback = False
                seek_target = 0 if no_duration else pt.start
                if seek_enabled:
                    try:
                        ok = await live_session.try_change_playback_position_async(seek_target) is True
                    except Exception:
                        ok = False
                    if ok and prev_enabled and pos_gt_3s:
                        await asyncio.sleep(max(0.0,float(_RELAXED_STEP_SETTLE_S)))
                        _,mid_entries,_ = await self._query_target_sessions(pinned_only=True)
                        moved = any(
                            point.confirms("MUSIC_RESTART",s,self.issued,stamp(),strict=False)
                            for _,s in mid_entries
                        )
                        if not moved:
                            need_prev_fallback = True
                            if mid_entries:
                                live_session = mid_entries[0][0]
                    elif not ok and prev_enabled and pos_gt_3s:
                        need_prev_fallback = True
                else:
                    need_prev_fallback = True
                if need_prev_fallback:
                    self._restart_via_prev = True
                    ok = await live_session.try_skip_previous_async() is True
                self.accepted = ok
                check(self.accepted,"media_refused")
                return

            if self.skill=="MUSIC_PREV":
                action = getattr(live_session,ACTIONS[self.skill][1])
                if claim is not None and not claim():
                    return
                self.sent = point
                self.issued = stamp()
                self._sent_mono = time.monotonic()
                ok1 = await action() is True
                self._prev_sent_count = 1
                self.accepted = ok1
                check(self.accepted,"media_refused")
                pos_gt_3s = (
                    point.timeline is not None
                    and _effective_timeline_position(point.timeline,point.status)-point.timeline.start>3*TICKS
                )
                await asyncio.sleep(max(0.0,float(_RELAXED_STEP_SETTLE_S)))
                _,mid_entries,_ = await self._query_target_sessions(pinned_only=True)
                mid_pool = [
                    (sess,s) for sess,s in mid_entries if s.track not in self._sibling_tracks
                ]
                changed_already = any(
                    point.confirms("MUSIC_PREV",s,self.issued,stamp(),strict=False)
                    for _,s in mid_pool
                )
                if not changed_already and mid_pool:
                    mid_sess,mid_sample = mid_pool[0]
                    reset_near_start = bool(
                        mid_sample.timeline is not None
                        and 0<=mid_sample.timeline.position-mid_sample.timeline.start<=5*TICKS
                    )
                    if pos_gt_3s or reset_near_start:
                        try:
                            ok2 = await mid_sess.try_skip_previous_async() is True
                        except Exception:
                            ok2 = False
                        if ok2:
                            self._prev_sent_count = 2
                return

            args = ()
            # Resolve the method on the fresh apartment wrapper before claim().
            action = getattr(live_session,ACTIONS[self.skill][1])
            if claim is not None and not claim():
                return
            self.sent = point
            self.issued = stamp()
            self._sent_mono = time.monotonic()
            self.accepted = await action(*args) is True
            check(self.accepted,"media_refused")
        run(send_relaxed())

    def verified(self):
        if not self.accepted:
            return False
        if self.launch_mode:
            if self.after is not None and self.after.status=="Playing":
                return True
            async def check_launched():
                _,entries,_ = await self._query_target_sessions(pinned_only=False,allow_empty_title=True)
                for _,s in entries:
                    if s.status=="Playing":
                        return s
                now_m = time.monotonic()
                smtc_sent = False
                if now_m-self._last_verify_play_mono>=0.7:
                    for sess,s in entries:
                        if s.available and s.status in ("Paused","Stopped","Opened","Closed"):
                            self._last_verify_play_mono = now_m
                            try:
                                smtc_sent = await sess.try_play_async() is True
                            except Exception:
                                smtc_sent = False
                            break
                if (
                    not smtc_sent
                    and self._verify_window_play_count<2
                    and now_m-self._last_verify_win_mono>=2.8
                ):
                    if _send_play_to_yandex_music_window():
                        self._verify_window_play_count += 1
                        self._last_verify_win_mono = now_m
                return None
            try:
                found = run(check_launched())
            except Exception:
                return False
            if found is not None:
                self.pinned_source = found.track.source
                self.after = found
                return True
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
        if (self.skill=="MUSIC_PREV" and self.accepted
                and time.monotonic()-self._sent_mono>=float(_PREV_SAME_TRACK_GRACE_S)):
            for after in pool:
                if (after.track==self.sent.track and after.status in ("Playing","Paused")
                        and after.timeline is not None
                        and 0<=after.timeline.start<after.timeline.end
                        and 0<=after.timeline.position-after.timeline.start<=5*TICKS):
                    self.after = after
                    return True
        return False
