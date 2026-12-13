"""Playback boundary with in-memory WinRT doubles. No system session request, audio or network."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/"src"),str(root/"verification")]
import winrt.windows.media.control as control
from skynet.assets import Assets
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.music import ACTIONS,TICKS
from skynet.native import Windows
from skynet.profile import check,LAB,token
from versions import previous

BASE = "2e11a33210f4fee4a8fbb5eba902a7122b889c58"
WORDS = {"MUSIC_PLAY":"включи музыку","MUSIC_PAUSE":"пауза","MUSIC_NEXT":"следующий трек",
         "MUSIC_PREV":"предыдущий трек","MUSIC_RESTART":"трек сначала"}


class Session:
    source_app_user_model_id = "fixture"
    def __init__(self):
        self.controls = SimpleNamespace(**{key:True for key,_ in ACTIONS.values()})
        self.title = "Пример"
        self.artist = "Тест"
        self.state = "Playing"
        self.start,self.end,self.low,self.high,self.at = 0,120,0,120,12
        self.updated = datetime(2026,1,1,tzinfo=timezone.utc)
        self.calls = []
        self.after = None
        self.accept = True
        self.on_read = None

    async def try_get_media_properties_async(self):
        if self.on_read:
            self.on_read()
        return SimpleNamespace(title=self.title,artist=self.artist,album_title="A",track_number=1)

    def get_playback_info(self):
        return SimpleNamespace(playback_status=SimpleNamespace(name=self.state.upper()),controls=self.controls)

    def get_timeline_properties(self):
        def seconds(n):
            return timedelta(seconds=n)
        return SimpleNamespace(start_time=seconds(self.start),end_time=seconds(self.end),
                min_seek_time=seconds(self.low),max_seek_time=seconds(self.high),position=seconds(self.at),
                last_updated_time=self.updated)

    async def action(self,name,value=None):
        self.calls.append([name,value])
        if self.after:
            self.after()
        elif name=="seek":
            self.at = value/TICKS
            self.updated = datetime.now(timezone.utc)
        elif name in ("next","previous"):
            self.title = "Другой"
        else:
            self.state = "Paused" if name=="pause" else "Playing"
        return self.accept

    def try_play_async(self):
        return self.action("play")
    def try_pause_async(self):
        return self.action("pause")
    def try_skip_next_async(self):
        return self.action("next")
    def try_skip_previous_async(self):
        return self.action("previous")
    def try_change_playback_position_async(self,value):
        return self.action("seek",value)


class Manager:
    def __init__(self):
        self.first,self.second = Session(),Session()
        self.current = self.first
        self.sessions = [self.first,self.second]

    async def request_async(self):
        return self

    def get_current_session(self):
        return self.current

    def get_sessions(self):
        return self.sessions


def isolated(stream):
    return patch.object(control,"GlobalSystemMediaTransportControlsSessionManager",stream)


def prior(work):
    old = previous(work,BASE,"services")
    manager = Manager()
    with isolated(manager):
        before = old.media()
        manager.current = manager.second
        old.media("MUSIC_PAUSE",before)
        accepted = old.media_ok(before,"MUSIC_PAUSE")
        check(accepted and not manager.first.calls and len(manager.second.calls)==1,"old substitution")
        manager.current = manager.first
        manager.first.at = 0
        stale = old.media_ok(before,"MUSIC_RESTART")
        check(stale,"old timestamp")
        manager.first.at = -1
        negative = old.media_ok(before,"MUSIC_RESTART")
        check(negative,"old negative position")
    return dict(base=BASE,receiver=[0,1],substitution=accepted,old_stamp=stale,negative=negative)


def trials(stand):
    assets = Assets(stand/"assets")
    port = Windows(assets,Understanding(),{})
    host = Host("desk-play-"+token(),True,platform=port)
    client = Console(host)
    rows = []
    def exercise(label,skill="MUSIC_RESTART",expected="DENIED",setup=None,between=None,voice=False):
        manager = Manager()
        first,other = manager.first,manager.second
        if skill=="MUSIC_PLAY":
            first.state = "Paused"
        if setup:
            setup(manager)
        text = WORDS[skill]
        with isolated(manager):
            if voice:
                uid = client.invoke("standby")["id"]
                proposal = client.invoke("final",uid,"скайнет "+text)
                check(proposal["text"]==text and not first.calls,"speech")
                r = client.invoke("review",proposal["review"])
            else:
                r = client.invoke("text",text)
            check(not first.calls and not other.calls,"premature call")
            if r["status"]=="ASK":
                check(r["code"]=="windows" and r["preview"]["skill"]==skill,"preview")
                if between:
                    between(manager)
                key = r["nonce"]
                r = client.invoke("approve",key)
                check(client.invoke("approve",key)["status"]=="DENIED","replay")
            check(r["status"]==expected and not other.calls and len(first.calls)<=1,label+str(r))
            if expected=="DENIED":
                check(not first.calls,label)
            if expected=="UNKNOWN":
                check(client.invoke("text",text)["code"]=="disabled_or_unresolved","unknown hold")
                [entry] = port.uncertain()
                client.invoke("reviewed",entry[0])
            rows.append([label,r["status"],r["code"],first.calls,len(other.calls)])
    def change(**values):
        def edit(manager):
            for k,v in values.items():
                setattr(manager.first,k,v)
        return edit
    def swap(m):
        m.current = m.second
    def lost(m):
        m.sessions = [m.second]
    def late(m):
        m.first.on_read = lambda:swap(m)
    def after(kind):
        def prepare(m):
            def effect():
                if kind=="replacement":
                    swap(m)
                    m.second.at = 0
                elif kind=="missing":
                    lost(m)
                elif kind=="artist":
                    m.first.artist = "Исправлено"
                elif kind=="no seek":
                    return
                else:
                    m.first.at = -1 if kind=="negative" else 0
                    if kind=="delayed":
                        m.first.updated += timedelta(seconds=1)
                    elif kind=="future":
                        m.first.updated = datetime.now(timezone.utc)+timedelta(hours=1)
                    elif kind!="stale":
                        m.first.updated = datetime.now(timezone.utc)
                    if kind=="track":
                        m.first.title = "Подмена"
                    if kind=="status":
                        m.first.state = "Paused"
            m.first.after = effect
        return prepare
    try:
        for skill,(flag,_) in ACTIONS.items():
            exercise(skill,skill,"SUCCEEDED",voice=True)
            exercise("disabled "+skill,skill,setup=lambda m:setattr(m.first.controls,flag,False))
            exercise("switch "+skill,skill,between=swap)
        exercise("paused seek",expected="SUCCEEDED",setup=change(state="Paused"))
        exercise("offset",expected="SUCCEEDED",setup=change(start=5,low=5))
        exercise("missing",setup=lambda m:setattr(m,"current",None))
        exercise("duplicate",setup=lambda m:m.sessions.append(m.first))
        exercise("gone",between=lost)
        exercise("late",between=late)
        exercise("cancel",between=lambda m:client.invoke("cancel"))
        exercise("range",setup=change(low=2))
        exercise("near start",setup=change(at=3))
        exercise("near end",setup=change(at=119))
        exercise("invalid",setup=change(at=-1))
        exercise("empty",setup=change(title=""))
        exercise("stopped",setup=change(state="Stopped"))
        exercise("rewound",between=change(at=4))
        exercise("moved",between=change(start=1))
        exercise("title",between=change(title="Новый"))
        exercise("feature lost",between=lambda m:setattr(m.first.controls,"is_playback_position_enabled",False))
        exercise("refusal",expected="UNKNOWN",setup=change(accept=False))
        for kind in ("replacement","missing","stale","negative","status","track","no seek","artist","delayed","future"):
            exercise("after "+kind,"MUSIC_NEXT" if kind=="artist" else "MUSIC_RESTART","UNKNOWN",setup=after(kind))
        # Windows MediaPlayer may list a second wrapper for the same current object.
        def wrapper(m):
            m.sessions = [m.second]
        exercise("wrapper",expected="SUCCEEDED",setup=wrapper)
        exercise("swapped wrapper",setup=wrapper,between=swap)
        exercise("ambiguous wrapper",setup=wrapper,between=lambda m:m.sessions.append(Session()))
        exercise("lost wrapper",setup=wrapper,between=lambda m:m.sessions.clear())
        exercise("foreign wrapper",setup=wrapper,between=lambda m:setattr(m.second,"source_app_user_model_id","other"))
        journal = [list(row) for row in host.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        check(len(journal)==19 and sum(r[1]=="REVIEWED" for r in journal)==11,"receipts")
        return dict(rows=rows,journal=journal)
    finally:
        host.close()


if __name__=="__main__":
    stand = Path(sys.argv[1]).resolve()
    check(LAB in stand.parents,"stand")
    with tempfile.TemporaryDirectory(dir=stand) as work:
        baseline = prior(Path(work))
    result = dict(kind="synthetic WinRT",previous=baseline,**trials(stand))
    out = stand/("playback-"+sys.argv[2]+".json")
    with out.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print(out)
