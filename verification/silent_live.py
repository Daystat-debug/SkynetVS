"""Separate, explicitly authorized local Windows test. Never part of unattended checks."""
import json
from pathlib import Path
import queue
import sys
import threading
import time
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"ops"),str(ROOT/"src")]
from skynet import music
from skynet.assets import Assets,sha
from skynet.host import Host
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token,LAB
from media import compiler
import subprocess,tempfile
def compile_player(work,name):
    exe,env = compiler()
    player = work/(name+".exe")
    src = ROOT/"verification/silent_player.cpp"
    subprocess.run([exe,"/nologo","/EHsc","/std:c++20","/O2","/MT","/Brepro",src,
                    "windowsapp.lib","shell32.lib","/link","/Brepro","/INCREMENTAL:NO","/OUT:"+str(player)],
                   cwd=work,env=env,check=True,timeout=90)
    return player


def empty():
    return not list(music.run(music.manager()).get_sessions())


def silence(path):
    pcm = bytes(16000*2*60)
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,16000,0,"NONE",""))
        w.writeframes(pcm)
    with wave.open(str(path),"rb") as w:
        check(w.getnframes()==60*16000 and w.readframes(w.getnframes())==pcm,"nonzero source")
    return sha(path)


def exercise(host,process,player,report):
    pipe = queue.Queue()
    def reader():
        for line in process.stdout:
            pipe.put(line)
    threading.Thread(target=reader,daemon=True).start()
    def observe():
        check(process.poll() is None,"player exited")
        process.stdin.write(b"s\n")
        process.stdin.flush()
        index,status,position,muted = map(int,pipe.get(timeout=3).split())
        check(muted==1,"player unmuted")
        return [index,status,position]
    def own(session):
        check(process.poll() is None and session is not None,"player unavailable")
        source = session.source_app_user_model_id.lower()
        check(source in {player.stem.lower(),player.name.lower(),str(player).lower()},"unexpected application identity")
    end = time.monotonic()+14
    while time.monotonic()<end:
        start = observe()
        if start[:2]==[0,1] and start[2]>5600:
            break
        time.sleep(.15)
    else:
        raise ValueError("no playback")
    m = music.run(music.manager())
    check(len(m.get_sessions())==1,"ambiguous session")
    own(m.get_current_session())
    report["owned"] = True
    a,b,c = m.get_current_session(),m.get_current_session(),m.get_sessions()[0]
    for obj in (a,b,c):
        own(obj)
    report["identity"] = [a==a,a==b,a==c,b==c]
    # Read only our own player. No artist, title, source or session identifiers in evidence.
    ctrl = a.get_playback_info().controls
    report["controls"] = [getattr(ctrl,flag) for flag,_ in music.ACTIONS.values()]
    t = music.Timeline.read(a)
    report["timeline"] = [t.start,t.end,t.low,t.high,t.position,t.updated<=music.stamp()]
    original = music.MediaAction.sample
    async def guarded(action):
        # Additional veto before any metadata read. No substitution of the receiver or observations.
        own(action.session)
        return await original(action)
    with patch.object(music.MediaAction,"sample",guarded):
        pause = ("пауза","MUSIC_PAUSE")
        play = ("включи музыку","MUSIC_PLAY")
        restart = ("трек сначала","MUSIC_RESTART")
        controls = [pause,play,("следующий трек","MUSIC_NEXT"),("предыдущий трек","MUSIC_PREV")]
        for text,skill in ([pause,restart] if report["mode"]=="paused" else controls+[pause,play,restart]):
            if skill=="MUSIC_PAUSE" and report["rows"]:
                time.sleep(5)
            before = observe()
            r = host.submit(host.event(text))
            if r["status"]=="ASK":
                check(r["code"]=="windows" and r["preview"]["skill"]==skill,"mapping")
                action = host.pending[3][4].apply.__self__
                own(action.session)
                check(action.before.track.title in {"Silence A","Silence B"} and action.current(),"track")
                r = host.confirm(r["nonce"])
                if skill=="MUSIC_RESTART" and action.sent is not None:
                    own(action.session)
                    sample = music.run(action.sample())
                    first,last = action.sent.timeline,sample.timeline
                    report["seek"] = dict(positions=[first.position,last.position],equal=action.sent.track==sample.track,
                        state=action.sent.status==sample.status,age=[first.updated-action.issued,
                        last.updated-action.issued,music.stamp()-action.issued],valid=last.valid(),
                        same=[first.start==last.start,first.end==last.end])
            time.sleep(.35)
            after = observe()
            report["rows"].append([skill,r["status"],r["code"],before,after])
            if r["status"]=="UNKNOWN" or (skill=="MUSIC_PAUSE" and after[1]!=0):
                break
    report["journal"] = [list(row) for row in host.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]


def main():
    stand = Path(sys.argv[1]).resolve()
    check(LAB in stand.parents and len(sys.argv)==4 and sys.argv[2]=="--own-muted-player" and sys.argv[3] in ("playing","paused"),"explicit live trial")
    sys.path.append(str(stand/"deps"))
    out = stand/("silent-"+token()+".json")
    report = dict(rows=[],owned=False,closed=False,mode=sys.argv[3])
    report["sources"] = {p.name:sha(p) for p in (Path(__file__),Path(__file__).with_name("silent_player.cpp"),
        *(ROOT/"src"/"skynet"/(name+".py") for name in ("host","music","native","win32","language")))}
    with tempfile.TemporaryDirectory(dir=stand) as tmp:
        work = Path(tmp)
        name = "SkynetVS.Lab.Silence"+token()
        player = compile_player(work,name)
        paths = [work/(s+".wav") for s in ("A","B")]
        report["wav"] = [silence(p) for p in paths]
        port = Windows(Assets(stand/"assets"),Understanding(),{})
        host = Host("desk-silent-"+token(),True,platform=port)
        try:
            check(empty(),"occupied")
            with subprocess.Popen([player,name,*paths],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                  cwd=work,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                try:
                    exercise(host,proc,player,report)
                finally:
                    if proc.poll() is None:
                        try:
                            proc.stdin.write(b"q\n")
                            proc.stdin.flush()
                            proc.wait(timeout=5)
                        except (OSError,subprocess.TimeoutExpired):
                            if proc.poll() is None:
                                proc.kill()
                                proc.wait(timeout=5)
                    report["exit"] = proc.returncode
                    report["closed"] = proc.poll() is not None
        except Exception as exc:
            report["error"] = str(exc) if type(exc) is ValueError and str(exc) in (
                "occupied","ambiguous session","player unavailable","unexpected application identity","track",
                "player exited","no playback","mapping","player unmuted") else type(exc).__name__
        finally:
            host.close()
            with out.open("x",encoding="utf-8",newline="\n") as f:
                json.dump(report,f,indent=2)
                f.write("\n")
            print(out)
            print({k:v for k,v in report.items() if k not in ("sources","wav")})


if __name__=="__main__":
    main()
