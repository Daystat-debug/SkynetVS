"""R38. Stop at a synthetic User32 boundary, including both pinned failing senders."""
from contextlib import ExitStack,closing,contextmanager,nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"src"),str(HERE)]
from skynet import applications,background,profile,win32 as win
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check
from skynet.responses import preview,VERIFIED
from audit import close_guard
from versions import previous

BASE = "dc0ca3de22b758f7df0422f9c9c8631112c8834c"
OLD = "20853fe7e379a1e3b9742bd65c6b5b40d73054d50e75cc3a895a3cce69a1c368"
REVIEW = "9eba73063925f394d2ffa595ebc52ffd409fc6fc"
REVIEW_ADAPTER = "939969528d029173ec4f37d0c5c9563ea0f1abc40586cf4f8b92553e77116f9b"
RACES = ("inside_identity","inside_claim")
WORDS = {"selected":"закрой выбранное окно","active":"закрой активное окно",
         "named":"закрой программу по имени маяк"}
A = [101,901,10,"Test","test.exe"]
B = [102,903,12,"Test","test.exe"]
REPLACEMENT = [101,902,11,"Test","test.exe"]
REUSED_PID = [101,901,11,"Test","test.exe"]
IMAGE = Path("test.exe")


class Receiver:
    """The recipient is resolved from the handle at send time, never from the plan."""
    def __init__(self,case):
        self.case = case
        self.live = {101:A,102:B}
        self.calls,self.effects,self.reads = [],[],[]
        self.trace = []
        self.entered,self.resume = Event(),Event()
        self.sending = False

    def pause(self):
        self.entered.set()
        check(self.resume.wait(8),"test gate")

    def GetWindowThreadProcessId(self,handle,out):
        pid = self.live[handle.value][1]
        win.c.cast(out,win.c.POINTER(win.w.DWORD))[0] = pid
        if self.sending:
            self.trace.append(["pid",pid])
        return 201

    def process(self,pid):
        # A process object keeps referring to the original PID even if its HWND moves.
        item = next(t for t in self.live.values() if t[1]==pid)
        return SimpleNamespace(create_time=lambda:item[2],name=lambda:item[4])

    def GetClassNameW(self,handle,buf,size):
        hwnd = handle.value
        if self.sending:
            if self.case=="inside_identity" and len(self.reads)==1:
                self.live[hwnd] = REPLACEMENT
            self.trace.append(["class",self.live[hwnd][1]])
        buf.value = self.live[hwnd][3]
        return len(buf.value)

    def title(self,hwnd):
        if self.sending and self.case in ("owner","birth"):
            self.live[hwnd] = REPLACEMENT if self.case=="owner" else REUSED_PID
        return "same"

    def GetForegroundWindow(self):
        return 101

    def focus(self,hwnd):
        target = self.live[hwnd]
        return (hwnd,201,*target[1:4])

    def IsWindowVisible(self,handle):
        return handle.value in self.live

    IsWindow = IsWindowVisible

    def disappear(self,hwnd):
        self.effects.append(self.live.pop(hwnd)[:3])

    def SendMessageTimeoutW(self,handle,number,*args):
        hwnd = handle.value
        # Count even an attempted second send to an already vanished window.
        self.calls.append([number,*self.live.get(hwnd,[hwnd,None,None])[:3]])
        check(number==16,"not WM_CLOSE")
        if self.case=="timeout":
            return 0
        self.disappear(hwnd)
        if self.case in ("sent_retire","sent_disable","late_disable"):
            self.pause()
        return 1


@contextmanager
def substitute(device,legacy=None):
    adapter = legacy or win
    sender,identify = adapter.msg,adapter.identity
    claim = background.BackgroundAction.claim
    def observe(hwnd):
        result = identify(hwnd)
        if device.sending:
            device.reads.append(result[:3])
        return result
    def reserve(job,wall,authorized,expires,deadline,valid):
        def during_validation():
            if device.case=="inside_claim":
                device.live[101] = REPLACEMENT
            device.trace.append(["claim",device.live[101][1]])
            return valid()
        return claim(job,wall,authorized,expires,deadline,during_validation)
    def instrument(*args,**kwargs):
        device.sending = True
        if device.case in ("armed_aba","revoke","retire"):
            device.pause()
        return sender(*args,**kwargs)
    with ExitStack() as stack:
        # Neither the old nor the current sender has a live user32 endpoint.
        for module in ([win,legacy] if legacy else [win]):
            stack.enter_context(patch.object(module,"u",device))
        stack.enter_context(patch.dict(sys.modules,psutil=SimpleNamespace(Process=device.process)))
        stack.enter_context(patch.object(adapter,"identity",observe))
        if device.case in RACES:
            stack.enter_context(patch.object(background.BackgroundAction,"claim",reserve))
        stack.enter_context(patch.object(win,"title",device.title))
        stack.enter_context(patch.object(win,"_focus_key",device.focus))
        stack.enter_context(patch.object(win,"msg",instrument))
        stack.enter_context(patch.object(applications,"image",lambda target:IMAGE))
        stack.enter_context(patch.object(applications,"local_gui",lambda path:(1,)))
        stack.enter_context(patch.object(background,"apartment",nullcontext))
        yield


class Hidden:
    def isVisible(self):
        return False


def owner(name,create=False):
    port = Windows(None,Understanding(),{})
    host = Host(name,create,platform=port,clock=lambda:1777770000)
    port.ui = Hidden()
    port.target = A.copy()
    return host


def journal(host):
    return [list(row) for row in host.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]


def reselect(port):
    port.target = B.copy()
    port.target = A.copy()


def offer(client,route):
    if route=="named":
        client.invoke("program",applications.Pin("маяк",IMAGE,(1,)))
    q = client.invoke("text",WORDS[route],"","original")
    if route=="named":
        check(q["code"]=="close_lookup" and client.host.platform.background.done.wait(5),"lookup")
        q = client.invoke("collect_background")
    check(q["code"]=="windows" and q["status"]=="ASK" and not journal(client.host),"consent")
    label = preview(q)
    check("#65" in label and "same" in label and "несохранённые" in label and
          ("На переднем плане" in label)==(route=="active"),"visible plan")
    return q


def denial(r,code):
    check((r["status"],r["code"])==("DENIED",code) and r.get("message") not in VERIFIED.values(),
          "expected "+code+" "+str(r))
    return r["code"]


def cross_profile():
    d = Receiver("cross")
    with substitute(d),closing(owner("left",True)) as left,closing(owner("right",True)) as right:
        a,b = Console(left),Console(right)
        qa,qb = offer(a,"selected"),offer(b,"selected")
        check(qa["preview"]==qb["preview"] and left.profile.scope!=right.profile.scope,"distinct profiles")
        refusals = [denial(b.invoke("approve",qa["nonce"]),"stale"),
                    denial(a.invoke("approve",qb["nonce"]),"stale")]
        check(bool(left.pending) and left.pending[0]==qa["nonce"]
              and bool(right.pending) and right.pending[0]==qb["nonce"],"foreign preserved offer")
        a.invoke("cancel")
        b.invoke("cancel")
        refusals.extend([denial(a.invoke("approve",qa["nonce"]),"stale"),
                         denial(b.invoke("approve",qb["nonce"]),"stale")])
        check(not d.calls and not journal(left) and not journal(right),"foreign grant")
        return dict(refusals=refusals,calls=d.calls,journals=[journal(left),journal(right)])


def trial(case,route="selected",legacy=None):
    name = ("old-" if legacy else "new-")+route+"-"+case
    d = Receiver(case)
    with substitute(d,legacy),ExitStack() as stack:
        def open_host(create=False):
            return stack.enter_context(closing(owner(name,create)))
        h = open_host(True)
        c,p = Console(h),h.platform
        q = offer(c,route)
        skill,nonce = q["preview"]["skill"],q["nonce"]
        check(not d.calls,"pre-approval dispatch")
        if case=="preview_aba":
            reselect(p)
        elif case=="preview_owner":
            d.live[101] = REPLACEMENT
        elif case=="new_session":
            h.close()
            h = open_host()
            c = Console(h)
            check(c.invoke("text",WORDS[route])["preview"]==q["preview"],"same plan")
        r = c.invoke("approve",nonce)
        job = None
        if case.startswith("preview_") or case=="new_session":
            denial(r,"stale" if case=="new_session" else "stale_target")
            check(not journal(h) and not h.platform.background,"unexpected grant")
        else:
            job = p.background
            try:
                check(r["status"]=="WAITING" and job.closing and journal(h)==[[skill,"ARMED"]],"intent")
                if case in ("armed_aba","revoke","retire","sent_retire","sent_disable","late_disable"):
                    sent = case in ("sent_retire","sent_disable","late_disable")
                    check(d.entered.wait(5) and job.claimed==sent and len(d.calls)==int(sent),"phase")
                    if case=="armed_aba":
                        reselect(p)
                    elif case in ("revoke","sent_disable","late_disable"):
                        c.invoke("disable",skill)
                        if case=="revoke":
                            check(job.cancelled.is_set(),"accepted cancellation")
                            c.invoke("enable",skill)
                        else:
                            check(not job.cancelled.is_set(),"already sent")
                            if case=="late_disable":
                                job.deadline = 0
                    else:
                        h.close()
                        successor = open_host()
                        check(journal(successor)==[[skill,"UNKNOWN"]],"prior owner")
                        denial(Console(successor).invoke("text",WORDS[route]),"disabled_or_unresolved")
            finally:
                d.resume.set()
                check(job.done.wait(5),"worker timeout")
            if h.closed:
                check(c.invoke("collect_background") is None and journal(successor)==[[skill,"UNKNOWN"]],
                      "stale receipt")
                h,c = successor,Console(successor)
                r = None
            else:
                if case=="receipt_aba":
                    check(job.result.status.value=="SUCCEEDED" and 101 not in d.live,"late selection")
                    reselect(p)
                r = c.invoke("collect_background")
                check(r and c.invoke("collect_background") is None,"single receipt")
                check(journal(h)==[[skill,r["status"]]],"journal outcome")
        state = journal(h)
        denial(c.invoke("approve",nonce),"stale")
        if case=="new_session":
            check(bool(h.pending) and h.pending[0]!=nonce,"preserved session offer")
            c.invoke("cancel")
        check(not h.pending,"stale approval")
        h.close()
        reopened = open_host()
        client = Console(reopened)
        replay = [denial(client.invoke("text",WORDS[route],"","original"),"consumed"),
                  denial(client.invoke("approve",nonce),"stale")]
        blocked = {}
        if state==[[skill,"UNKNOWN"]]:
            if case=="late_disable":
                # The unresolved operation alone must keep every close route blocked.
                client.invoke("enable",skill)
            for mode,words in WORDS.items():
                blocked[mode] = denial(client.invoke("text",words),"disabled_or_unresolved")
            if case=="timeout":
                check(101 in d.live and len(d.calls)==1,"timeout while live")
                d.disappear(101)  # delayed delivery of the sole request
            replay.append(denial(client.invoke("text",WORDS[route]),"disabled_or_unresolved"))
        check(journal(reopened)==state and not reopened.pending and not reopened.world.snapshot()[0],
              "changed after restart")
        check(d.live.get(102)==B,"other window")
        return dict(case=case,route=route,reads=d.reads,calls=d.calls,effects=d.effects,
                    **({"trace":d.trace} if case in RACES else {}),
                    claimed=job.claimed if job else False,worker=job.result.status.value if job else None,
                    reply=[r["status"],r["code"],r["message"]] if r else None,
                    journal=state,replay=replay,blocked=blocked,remaining=[t[:3] for t in d.live.values()])


def run(root):
    # Only the adapter changes between each negative control and its current counterpart.
    os.environ["GIT_NO_LAZY_FETCH"] = "1"
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        prior = previous(Path(tmp),BASE,"win32")
        check(sha256(Path(prior.__file__).read_bytes()).hexdigest()==OLD,"baseline")
        before = [trial("owner",route,prior) for route in ("selected","named")]
        reviewed = previous(Path(tmp),REVIEW,"win32")
        check(sha256(Path(reviewed.__file__).read_bytes()).hexdigest()==REVIEW_ADAPTER,"review adapter")
        review = dict(base=REVIEW,adapter=REVIEW_ADAPTER,
                      before=[trial(case,route,reviewed) for route in WORDS for case in RACES])
    rows = [trial(case,route) for route in WORDS for case in ("stable","owner")]
    rows.extend(trial(case) for case in ("birth","preview_aba","preview_owner","new_session",
                                         "armed_aba","revoke","sent_disable","late_disable","retire","sent_retire",
                                         "receipt_aba","timeout"))
    rows.extend(trial(case,route) for route in WORDS for case in RACES)
    return dict(base=BASE,prior=OLD,current=sha256(Path(win.__file__).read_bytes()).hexdigest(),
                before=before,review=review,rows=rows,cross=cross_profile())


def main(stand,uid):
    check(stand.resolve(strict=True)==stand and profile.LAB in stand.parents
          and re.fullmatch("[0-9a-f]{12}",uid),"stand")
    root = stand/("r38-"+uid)
    root.mkdir()
    check(root.resolve(strict=True)==root,"fixture root")
    with patch.object(profile,"LAB",root):
        data = run(root)
    close_guard(data)
    path = root/"close-guard.json"
    with path.open("x",encoding="utf8",newline="\n") as f:
        json.dump(data,f,ensure_ascii=False,indent=2,sort_keys=True)
        f.write("\n")
    print(path)


if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
