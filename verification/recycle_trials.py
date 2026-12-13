"""Only files created in a new lab directory. No real bin lookup, no Shell execution."""
import ctypes as c
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

if __name__=="__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"src"),str(Path(__file__).resolve().parent)]
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

from skynet import recycle as binop,win32 as win
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token,LAB
from versions import previous

BASE = "4081ba7cada36537c063ec8fce3bed848813816a"
WORDS = "очисти корзину"


def prior(assets,work):
    native = previous(work,BASE,"native")
    port = native.Windows(assets,None,{"system":True})
    current = ["first","second"]
    sent = []
    def clear(*args):
        sent.extend(current)
        current.clear()
        return -1
    with patch.object(native.win,"shell") as stub,patch.object(native.win,"recycle_state",
             side_effect=lambda:[len(current)*4,len(current)]):
        stub.SHEmptyRecycleBinW.side_effect = clear
        request = port.plan("EMPTY_RECYCLE_BIN","","synthetic")
        current[1] = "substitute"
        check(request.fresh(),"old count")
        request.apply()
        check(request.verify() and sent==["first","substitute"],"old false success")
        return ["substitute",-1,True]


def fixture(work):
    area = work/"items"
    area.mkdir()
    folder = c.POINTER(binop.Item)()
    check(win.shell.SHCreateItemFromParsingName(str(area),None,c.byref(binop.Item._iid_),
                                               c.byref(folder))==0,"test folder")
    rows = {}
    for name in ("first","second","substitute"):
        (area/(name+".txt")).write_bytes(b"test")
        found = binop.children(folder)
        [identity] = set(found)-set(rows)
        rows[identity] = found[identity]
    check(set(binop.children(folder))==set(rows),"stable")
    # Only queue declarations for two disposable fixtures, then discard the operation.
    # No PerformOperations here. Use the same COM interface to deliver explicit test callbacks.
    batch = binop.operation()
    with binop.pidl(folder) as parent:
        proof = binop.Receipts(list(rows)[:2],lambda item:binop.key(parent,item),lambda:True)
        sink = proof.QueryInterface(binop.Sink)
        for obj in list(rows.values())[:2]:
            check(batch.DeleteItem(obj,sink)==0 and sink.PreDeleteItem(0,obj)==0 and
                  sink.PostDeleteItem(0,obj,0,None)==0,"sink")
        check(proof.verified() and sink.PreDeleteItem(0,list(rows.values())[2])<0
              and not proof.verified(),"unexpected item")
        del batch,sink,proof
    check(set(binop.children(folder))==set(rows),"unchanged")
    return folder,rows


def trials(app,assets,stand):
    with tempfile.TemporaryDirectory(dir=stand) as td:
        work = Path(td)
        report = dict(base=BASE,prior=prior(assets,work),staged_only=2,rows=[])
        folder,items = fixture(work)
        with (patch.object(binop,"root",return_value=folder),
              patch.object(win.shell,"SHQueryRecycleBinW",side_effect=AssertionError("real bin")) as query,
              patch.object(win.shell,"SHEmptyRecycleBinW",side_effect=AssertionError("real clear")) as clear,
              patch.object(binop,"operation",side_effect=AssertionError("real operation")) as real):
            exercise(app,assets,items,report)
            check(not query.called and not clear.called and not real.called,"real call")
        check(set(binop.children(folder))==set(items) and all(f.read_bytes()==b"test"
              for f in (work/"items").iterdir()),"fixture unchanged")
        report["unchanged"] = len(items)
        return report


def exercise(app,assets,items,report):
    first,second,other = items
    name = "desk-bin-"+token()
    now = [1777770000]
    port = Windows(assets,Understanding(),dict(DEFAULTS,system=True))
    host = Host(name,True,platform=port,clock=lambda:now[0])
    client = Console(host)
    window = Desktop(client,True)
    def run(case,expected,calls=0):
        console = [((3,4,5),False)]
        current = [first,second] if case!="empty" else []
        sent,queue,seen = [],[],[]
        port.options["recycle"] = case!="disabled"
        def totals():
            seen.append(1)
            if case=="limit":
                return [9999,binop.LIMIT+1]
            return [4*len(current),len(current)+int(case=="missing")]
        def listing(folder):
            if case=="lost" and sent:
                raise ValueError("lost")
            if case=="late" and sent and not current:
                if len(seen)-sent[0]>2:
                    current.append(other)
            return {k:items[k] for k in current}
        class Batch:
            def SetOwnerWindow(self,owner):
                return 0
            def DeleteItem(self,item,sink):
                queue.append((item,sink))
                if len(queue)==2:
                    if case=="during":
                        current[1] = other
                    elif case=="late_clock":
                        now[0] += 16
                    elif case=="withdraw":
                        port.options["recycle"] = False
                return -1 if case=="stage_error" else 0
            def PerformOperations(self):
                check(not sent and len(queue)==2,"one selected batch")
                check({binop.identify(i) for i,s in queue}=={first,second},"frozen set")
                sent.append(len(seen))
                if case=="arrival":
                    current.append(other)
                if case=="foreign":
                    console[0] = ((3,4,6),False)
                if case=="timeout":
                    now[0] += 16
                if case=="exception":
                    raise RuntimeError("interruption")
                for i,(item,sink) in enumerate(queue):
                    if i==1 and case=="partial":
                        break
                    if i==1 and case=="unexpected":
                        item = items[other]
                    if sink.PreDeleteItem(0,item)!=0:
                        break
                    if case=="repeat":
                        check(sink.PreDeleteItem(0,item)<0,"replay callback")
                        break
                    current.remove(binop.identify(item))
                    if case!="no_receipt":
                        hr = -1 if case=="post_error" else 0
                        created = 1 if case=="recycled" else None
                        if sink.PostDeleteItem(0,item,hr,created)!=0:
                            break
                return -1 if case=="error" else 0
            def GetAnyOperationsAborted(self,ptr):
                ptr._obj.value = case=="aborted"
                return -1 if case=="abort_unknown" else 0
        with (patch.object(win,"console_lock",side_effect=lambda:console[0]),
              patch.object(win,"recycle_state",side_effect=totals),
              patch.object(binop,"children",side_effect=listing),
              patch.object(win.u,"IsWindow",return_value=True),
              patch.object(binop,"operation",side_effect=Batch)):
            if case=="voice":
                ticket = client.invoke("listen")["id"]
                proposal = client.invoke("final",ticket,WORDS)
                check(not host.pending and not seen,"transcript")
                q = client.invoke("review",proposal["review"])
            else:
                q = client.invoke("text",WORDS)
            if q["status"]=="ASK":
                check(q["code"]=="windows" and "Объектов — 2" in q["preview"]["target"] and
                      "8 байт" in q["preview"]["target"] and first not in str(q) and not queue,"preview")
                if case=="change":
                    current[1] = other
                if case=="order":
                    current.reverse()
                if case=="locked":
                    console[0] = ((3,4,5),True)
                if case=="cancel":
                    client.invoke("cancel")
                if case=="expiry":
                    now[0] = q["until"]
                if case=="revoke":
                    port.options["recycle"] = False
                if case in ("voice","qt_no"):
                    with patch.object(window,"confirm",return_value=case=="voice") as decision:
                        result = window.handle(q,voice=case=="voice")
                        check(decision.call_count==1 and "безвозвратно" in decision.call_args.args[0],"qt")
                        if case=="qt_no":
                            result = client.invoke("approve",q["nonce"])
                else:
                    result = client.invoke("approve",q["nonce"])
                check(client.invoke("approve",q["nonce"])["status"]=="DENIED","nonce replay")
            else:
                result = q
            check(result["status"]==expected and len(sent)==calls,case+str(result))
            check(("Корзина пуста." in result["message"])==(expected=="SUCCEEDED"),case)
            if case=="disabled":
                check(not seen,"no read without separate permission")
            if case=="arrival":
                check(current==[other],"new item")
            if expected=="UNKNOWN":
                check(client.invoke("text",WORDS)["code"]=="disabled_or_unresolved","post hold")
                [entry] = port.uncertain()
                if case!="exception":
                    client.invoke("reviewed",entry[0])
            report["rows"].append([case,expected,result["code"],len(queue),len(sent),len(current)])
    try:
        window.show()
        app.processEvents()
        for case in ("disabled","empty","missing","limit","change","locked","revoke","cancel","expiry","qt_no"):
            run(case,"DENIED")
        for case in ("stage_error","during","late_clock","withdraw"):
            run(case,"FAILED")
        for case in ("arrival","partial","aborted","abort_unknown","error","foreign","timeout",
                     "repeat","unexpected","post_error","no_receipt","recycled","lost","late"):
            run(case,"UNKNOWN",1)
        for case in ("voice","order"):
            run(case,"SUCCEEDED",1)
        run("exception","UNKNOWN",1)
    finally:
        window.exit()
        app.processEvents()
        host.close()
    h = Host(name,False,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    try:
        check(Console(h).invoke("text",WORDS)["code"]=="disabled_or_unresolved","restart")
        report["journal"] = [s for s, in h.profile.db.execute(
            "SELECT state FROM external WHERE skill='EMPTY_RECYCLE_BIN' ORDER BY rowid")]
    finally:
        h.close()


if __name__=="__main__":
    from PySide6.QtWidgets import QApplication
    from skynet.assets import Assets
    stand = Path(sys.argv[1]).resolve(strict=True)
    check(stand.parent==LAB,"stand")
    data = trials(QApplication([]),Assets(stand/"assets"),stand)
    report = stand/("recycle-"+sys.argv[2]+".json")
    with report.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(data,f,indent=2,ensure_ascii=False)
    print(report)
