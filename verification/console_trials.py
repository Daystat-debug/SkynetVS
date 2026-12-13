"""Local console observations are synthetic here. Neither old nor new code may lock Windows."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from skynet import win32
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token
from versions import previous

BASE = "4a0ac6bb91cafa052aa1b39a1d8140ab52810240"
WORDS = "заблокируй экран"


def decode():
    raw = win32._SessionInfo()
    raw.level = 1
    d = raw.data
    d.session,d.state,d.logon,d.connected = 8,0,9,10
    for value in (0,1):
        d.flags = value
        check(win32._lock_state(raw,8)==((8,9,10),value==0),"session flags")
    denied = []
    for field,value in (("level",2),("state",4),("session",9),("flags",-1),("logon",0),("connected",0)):
        node = raw if field=="level" else d
        old = getattr(node,field)
        setattr(node,field,value)
        try:
            win32._lock_state(raw,8)
            raise AssertionError(field)
        except ValueError:
            denied.append(field)
        finally:
            setattr(node,field,old)
    return denied


def prior(assets,stand):
    with tempfile.TemporaryDirectory(dir=stand) as work:
        native = previous(Path(work),BASE,"native")
        port = native.Windows(assets,None,{"system":True})
        with patch.object(native.win,"u") as fake:
            fake.LockWorkStation.return_value = True
            plan = port.plan("LOCK_SCREEN","","test")
            plan.apply()
            check(plan.handoff and plan.verify() is False and fake.LockWorkStation.call_count==1,"old handoff")
    return [True,False]


def trials(app,assets,stand):
    data = dict(base=BASE,previous=prior(assets,stand),invalid=decode(),rows=[])
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    now = [1777770000]
    h = Host("desk-lock-"+token(),True,platform=port,clock=lambda:now[0])
    client = Console(h)
    window = Desktop(client,True)
    scope,other = (8,9,10),(8,9,11)
    def exercise(label,expected,calls=0):
        current = [scope,label=="locked"]
        reads = []
        def read():
            reads.append(len(reads))
            if label=="unavailable" or (label=="lost" and sent.called):
                raise ValueError("console_unavailable")
            if label=="last" and len(reads)==4:
                current[0] = other
            if label=="delay" and len(reads)>=7:
                current[1] = True
            return tuple(current)
        def request():
            if label=="failed":
                raise ValueError("lock")
            if label=="foreign":
                current[0] = other
            if label not in ("unchanged","delay"):
                current[1] = True
        port.options["system"] = label!="disabled"
        window.options["spoken"] = label=="voice"
        if label=="recording":
            port.recorder.proc = object()
        with patch.object(win32,"console_lock",side_effect=read),patch.object(win32,"request_lock",side_effect=request) as sent:
            if label=="voice":
                uid = client.invoke("standby")["id"]
                proposal = client.invoke("final",uid,"скайнет "+WORDS)
                check(not sent.called and not h.pending,"unapproved transcript")
                result = client.invoke("review",proposal["review"])
            else:
                result = client.invoke("text",WORDS)
            if result["status"]=="ASK":
                check(result["preview"]["skill"]=="LOCK_SCREEN" and not sent.called,"lock preview")
                nonce = result["nonce"]
                if label=="change":
                    current[0] = other
                if label=="external":
                    current[1] = True
                if label=="revoke":
                    port.options["system"] = False
                if label=="cancel":
                    client.invoke("cancel")
                if label=="expire":
                    now[0] += 16
                if label=="voice":
                    window.standby = True
                    with patch.object(window,"confirm",return_value=True) as confirm,patch.object(window,"say") as say:
                        result = window.handle(result,voice=True)
                        check(confirm.call_count==1 and not window.standby and not say.called,"quiet after lock")
                else:
                    result = client.invoke("approve",nonce)
                check(client.invoke("approve",nonce)["status"]=="DENIED","duplicate")
            port.recorder.proc = None
            check(result["status"]==expected and sent.call_count==calls,label+str(result))
            if expected=="UNKNOWN":
                check(client.invoke("text",WORDS)["code"]=="disabled_or_unresolved","unknown hold")
                [entry] = port.uncertain()
                client.invoke("reviewed",entry[0])
            check(sent.call_count==calls and ("Windows подтвердила" in result["message"])==(expected=="SUCCEEDED"),label)
            data["rows"].append([label,expected,result["code"],calls])
    try:
        with patch.object(win32.u,"LockWorkStation",side_effect=AssertionError("unexpected call")) as blocked:
            for label in ("disabled","locked","unavailable","recording","change","external","revoke","cancel","expire"):
                exercise(label,"DENIED")
            exercise("last","UNKNOWN")
            for label in ("unchanged","foreign","lost","failed"):
                exercise(label,"UNKNOWN",1)
            for label in ("delay","voice"):
                exercise(label,"SUCCEEDED",1)
            check(not blocked.called,"system call")
        data["journal"] = [s for s, in h.profile.db.execute("SELECT state FROM external WHERE skill='LOCK_SCREEN' ORDER BY rowid")]
        check(data["journal"]==["REVIEWED"]*5+["SUCCEEDED"]*2,"lock journal")
        return data
    finally:
        port.recorder.proc = None
        window.exit()
        app.processEvents()
        h.close()
