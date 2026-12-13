"""Real files and subprocess shutdown, synthetic content only. No capture, picker or playback."""
from pathlib import Path
import os
import subprocess
import sys
import time
from unittest.mock import patch

from skynet import recording
from skynet.assets import sha
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import LAB,check


# This producer only copies a fixture on EOF. It cannot reach a microphone or screen.
PRODUCER = """
import sys
from pathlib import Path
with Path(sys.argv[2]).open('xb') as f:
    print("READY",flush=True)
    sys.stdin.buffer.read()
    f.write(Path(sys.argv[1]).read_bytes())
"""


def ready(r):
    from skynet.services import recording_key
    check(r.proc.stdout.readline(80).strip()==b"READY","producer")
    r.key = recording_key(r.path)
    r.started = time.monotonic()


# Fail the actual process before unwinding the export operation. This consumes
# a test consent for one verified fixture in a disposable profile only.
CRASH = """
import os,sys
from pathlib import Path
sys.path[:0]=[sys.argv[1],sys.argv[2]]
from skynet import recording
from skynet.assets import Assets
from skynet.host import Host
from skynet.interface import Console
from skynet.native import Windows
from skynet.language import Understanding
from skynet.profile import check,LAB
stand = Path(sys.argv[2]).parent
name,when,mode = sys.argv[3:]
port = Windows(Assets(stand/'assets'),Understanding(None),{})
host = Host(name,platform=port)
c = Console(host)
if mode=="worker":
    # No interactive window in the process that will be killed.
    port.ui = object()
port.export_item = '2'*32+'.mp4'
port.export_destination = LAB/('exports-'+host.profile.path.name)/(when+'.mp4')
def cut(src,out,size):
    out.write(src.read(128))
    out.flush()
    os.fsync(out.fileno())
    os._exit(81)
def abort(*args):
    os._exit(82)
q = c.invoke('text','сохрани копию записи')
check(q['preview']['skill']=='EXPORT_RECORDING','unexpected operation')
if when=='copy':
    recording.shutil.copyfileobj = cut
else:
    recording.identical = abort
result = c.invoke('approve',q['nonce'])
if mode=="worker":
    check(result["status"]=="WAITING","worker missing")
    port.background.done.wait(10)
raise ValueError('missing failure')
"""


def interrupted(assets,fixtures,label,root,open_profile,mode):
    events = []
    for when,code in (("copy",81),("observe",82)):
        proc = subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",CRASH,
                               Path(__file__).resolve().parents[1]/"src",fixtures.parent/"deps",label,when,mode],
                              creationflags=subprocess.CREATE_NO_WINDOW,timeout=30)
        check(proc.returncode==code,"crash point")
        dest = root/(when+".mp4")
        p,c = open_profile(False)
        try:
            profile = c.host.profile
            [pending] = p.uncertain()
            check(pending[1]=="EXPORT_RECORDING" and not c.host.pending,"unresolved export")
            state = profile.db.execute("SELECT state FROM external WHERE id=?",(pending[0],)).fetchone()[0]
            check(state=="UNKNOWN","unexpected finalization")
            parts = list(root.glob("*.partial"))
            size = sum(t.stat().st_size for t in parts)
            check(len(parts)==int(code==81) and size==(128 if code==81 else 0),"partial")
            check(dest.exists()==(code==82) and (code==81 or sha(dest)==sha(fixtures/"both.mp4")),"publish")
            p.export_item,p.export_destination = "2"*32+".mp4",root/"blocked.mp4"
            result = c.invoke("text","сохрани копию записи")
            check(result["code"]=="disabled_or_unresolved" and not p.export_destination.exists(),"no retry")
            c.invoke("reviewed",pending[0])
            events.append([when,code,state,size,dest.exists(),result["code"]])
            for t in parts:
                check(t.resolve()==t and t.parent==root and t.stat().st_nlink==1 and
                      t.read_bytes()==(fixtures/"both.mp4").read_bytes()[:128],"test partial")
                t.unlink()
        finally:
            c.host.close()
    return events


def trials(assets,fixtures,uid):
    label = "desk-files-"+uid
    kinds = [("tone.m4a",False,True),("both.mp4",True,True),("video.mp4",True,False)]
    events = []
    def open_profile(create):
        port = Windows(assets,Understanding(None),DEFAULTS.copy())
        return port,Console(Host(label,create,platform=port))
    p,c = open_profile(True)
    profile = c.host.profile
    root = LAB/("exports-"+profile.path.name)
    first,second,third = [str(i)*32+Path(k[0]).suffix for i,k in enumerate(kinds,1)]
    def produce(name,spec):
        r = p.recorder
        fixture,screen,audio = spec
        r.path = profile.path/name
        r.finalized,r.expected,r.receipt = False,(screen,audio),None
        r.proc = subprocess.Popen([sys.executable,"-I","-S","-B","-c",PRODUCER,fixtures/fixture,r.path],
                                  stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
        ready(r)
    def ask(text="сохрани копию записи",skill="EXPORT_RECORDING"):
        result = c.invoke("text",text)
        check(result.get("code")=="windows" and result["preview"]["skill"]==skill,"request "+str(result))
        return result["nonce"]
    def decision(test,nonce,expected):
        result = c.invoke("approve",nonce)
        check(result["status"]==expected,test+str(result))
        replay = c.invoke("approve",nonce)
        check(replay["status"]=="DENIED","duplicate")
        events.append([test,result["status"],result["code"],replay["status"]])
    def reject(test):
        result = c.invoke("text","сохрани копию записи")
        check(result["status"]=="DENIED",test)
        events.append([test,result["status"],result["code"],None])
    def close():
        if p.recorder.proc:
            p.recorder.stop()
        c.host.close()
    try:
        for i,name in enumerate((first,second)):
            produce(name,kinds[i])
            decision("finish "+name[-3:],ask("останови запись","STOP_RECORDING"),"SUCCEEDED")
        check(recording.recordings(profile)==[second,first],"library")
        # A controlled window exit finalizes the third file without a spoken command.
        w = Desktop(c,True)
        produce(third,kinds[2])
        with patch("skynet.desk.QMessageBox.warning",side_effect=AssertionError("unexpected warning")):
            from PySide6.QtWidgets import QApplication
            w.exit()
            end = time.monotonic()+10
            while p.ui and time.monotonic()<end:
                QApplication.processEvents()
                time.sleep(.01)
        check(p.recorder.proc is None and p.ui is None and not w.isVisible(),"exit")
    finally:
        close()
    root.mkdir()
    crashes = interrupted(assets,fixtures,label,root,open_profile,"foreground")
    dest = root/"observe.mp4"
    check(dest.resolve()==dest and dest.stat().st_nlink==1 and
          sha(dest)==sha(fixtures/"both.mp4"),"owned output")
    dest.unlink()
    background = interrupted(assets,fixtures,label,root,open_profile,"worker")
    p,c = open_profile(False)
    profile = c.host.profile
    try:
        check(recording.recordings(profile)==[third,second,first] and p.recorder.path is None,"cold library")
        reject("no selection")
        chosen = root/"Копии"
        chosen.mkdir()
        p.export_folder,p.export_item = chosen,first
        dest = p.export_destination = chosen/"Мой тест (1).m4a"
        nonce = ask()
        c.invoke("cancel")
        decision("cancel",nonce,"DENIED")
        check(not dest.exists(),"cancelled export")
        nonce = ask()
        p.export_item = second
        decision("changed selection",nonce,"DENIED")
        p.export_item = first
        nonce = ask()
        p.export_folder = None
        decision("withdraw folder",nonce,"DENIED")
        p.export_folder = chosen
        nonce = ask()
        chosen.rename(root/"old")
        chosen.mkdir()
        decision("changed directory",nonce,"DENIED")
        nonce = ask()
        with dest.open("xb") as f:
            f.write(b"other")
        decision("race",nonce,"DENIED")
        check(dest.read_bytes()==b"other","competing file")
        reject("existing")
        for test,target in [("wrong suffix",chosen/"test.mp4"),("reserved",chosen/"CON.m4a"),
                            ("traversal",chosen/".."/"test.m4a"),("outside",profile.path/"test.m4a")]:
            p.export_destination = target
            reject(test)
        p.export_destination = dest = chosen/"short.m4a"
        def interrupt(src,out,size):
            out.write(src.read(128))
            raise OSError("injected write fault")
        with patch.object(recording.shutil,"copyfileobj",interrupt):
            decision("write fault",ask(),"UNKNOWN")
        check(not dest.exists() and not list(chosen.glob("*.partial")),"partial file")
        [pending] = p.uncertain()
        reject("unresolved")
        c.invoke("reviewed",pending[0])
        decision("explicit retry",ask(),"SUCCEEDED")
        w = Desktop(c,True)
        media = chosen/"Видео.mp4"
        prompts = []
        try:
            def select(*args):
                return args[3][1],True
            def consent(message):
                check(second in message and str(media) in message,"UI preview")
                prompts.append(True)
                return True
            with patch("skynet.desk.QInputDialog.getItem",select),patch(
                    "skynet.desk.QFileDialog.getSaveFileName",return_value=(str(media),"")),patch.object(
                    w,"confirm",consent):
                w.export_recording(True)
                check(p.background and p.background.transfer and p.background.done.wait(8),"Qt copy")
                w.poll()
                check(not p.background and not p.uncertain(),"Qt receipt")
            check(prompts==[True] and not any([p.export_item,p.export_folder,p.export_destination]),"one consent")
            reject("consumed selection")
        finally:
            w.exit()
        p.export_item,p.export_destination = third,root/"silent.mp4"
        decision("silent",ask(),"SUCCEEDED")
        copies = []
        for output,item,spec in zip([dest,media,p.export_destination],[first,second,third],kinds):
            fixture,screen,audio = spec
            check(sha(fixtures/fixture)==sha(profile.path/item)==sha(output),"wrong copy")
            data = recording.inspect_media(assets,output,screen,audio)
            copies.append([fixture,output.stat().st_size,sha(output),data["ms"]])
        p.export_item,p.export_destination = first,root/"again.m4a"
        nonce = ask()
        source = profile.path/first
        stat = source.stat()
        with source.open("r+b") as f:
            f.seek(-1,2)
            v = f.read(1)
            f.seek(-1,2)
            f.write(bytes([v[0]^1]))
        os.utime(source,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        decision("same metadata",nonce,"UNKNOWN")
        check(not p.export_destination.exists() and not list(root.rglob("*.partial")),"changed source")
        c.invoke("reviewed",p.uncertain()[0][0])
        reject("changed bytes")
        profile.db.execute("UPDATE recordings SET checksum=? WHERE name=?",("0"*64,third))
        p.export_item,p.export_destination = third,root/"tamper.mp4"
        reject("damaged receipt")
        produce("4"*32+".mp4",("tone.m4a",True,True))
        decision("bad streams",ask("останови запись","STOP_RECORDING"),"UNKNOWN")
        check(recording.recordings(profile)==[third,second,first],"bad receipt")
        log = [list(r) for r in profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        return dict(producer="fixture copy on EOF",crashes=crashes,background=background,events=events,copies=copies,operations=log,consents=len(prompts))
    finally:
        close()
