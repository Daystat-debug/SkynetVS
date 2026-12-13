"""IP scope and network policy with all external transports replaced."""
from unittest.mock import patch

from skynet import services
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.native import Windows
from skynet.profile import check
from skynet.responses import spoken_reply


def trials(assets,uid):
    scopes = []
    for expected,phrases in [
        ("local",("ай пи","покажи мой айпи","назови внутренний ip-адрес","какой у меня локальный айпи?")),
        ("public",("скажи мой внешний ай пи","определи публичный ip адрес","какой у меня наружный ip?")),
        ("deny",("не показывай внешний ip","мой ip или внешний","мой внешний и локальный ip",
                 "он сказал покажи внешний ip","если нужен внешний ip","мой внешний ip на сайте",
                 "покажи внешний ip потом открой блокнот","расскажи о внешнем ip"))]:
        for text in phrases:
            intent = parse(text)
            check((intent.skill=="DENY" if expected=="deny" else
                   intent.skill=="SHOW_IP" and intent.value==expected),"scope")
            scopes.append([text,expected])
    sites = []
    state = ["ok"]
    body = b"8.8.8.8"
    class Response:
        length = None
        def __enter__(self):
            self.status = 302 if state[0]=="redirect" else 200
            return self
        def __exit__(self,*args):
            pass
        def getheader(self,key,default):
            return "text/html" if state[0]=="html" else "text/plain; charset=UTF-8"
        def read(self,n):
            check(n==65,"read limit")
            if state[0]=="short":
                self.length = 5
            return {"private":b"192.168.1.1","loopback":b"127.0.0.1","multicast":b"224.0.0.1",
                    "two":body+b" "+body,"long":bytes(65),"empty":b"","ipv6":b"::1",
                    "invalid":b"999.255.0.1"}.get(state[0],body)
    class Connection:
        def __init__(self,host,timeout):
            check(host=="api.ipify.org" and timeout==4,"fixed site")
        def request(self,method,path,headers):
            check((method,path)==("GET","/") and headers=={"Accept":"text/plain","Connection":"close"},
                  "request shape")
            sites.append(state[0])
            if state[0]=="timeout":
                raise TimeoutError()
        def getresponse(self):
            return Response()
        def close(self):
            pass
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-address-"+uid,True,platform=port)
    c = Console(h)
    text = "покажи внешний ip"
    rows = []
    try:
        with patch("http.client.HTTPSConnection",Connection):
            check(c.invoke("text",text)["code"]=="network_disabled","blocked")
            port.options["network"] = True
            for mode in ("cancel","permission","spoken","destination"):
                q = c.invoke("text",text)
                check(q["code"]=="windows" and "api.ipify.org" in q["preview"]["target"],"endpoint")
                if mode=="cancel":
                    c.invoke("cancel")
                elif mode=="permission":
                    port.options["network"] = False
                elif mode=="spoken":
                    check(c.invoke("text","да",q["nonce"])["status"]=="DENIED","spoken")
                with patch.object(services,"IP_SITE","invalid.example" if mode=="destination" else services.IP_SITE):
                    result = c.invoke("approve",q["nonce"])
                check(result["status"]=="DENIED" and not sites,"late scope")
                port.options["network"] = True
                rows.append([mode,result["status"],len(sites)])
            for mode in ("redirect","html","short","private","loopback","multicast","two","long",
                         "empty","ipv6","invalid","timeout","ok"):
                state[0] = mode
                q = c.invoke("text",text)
                total = len(sites)
                result = c.invoke("approve",q["nonce"])
                check(c.invoke("approve",q["nonce"])["status"]=="DENIED" and
                      len(sites)==total+1 and port.response is None,"single send")
                if mode!="ok":
                    check(result["status"]=="UNKNOWN" and not result["value"] and
                          c.invoke("text",text)["code"]=="disabled_or_unresolved","unknown")
                    c.invoke("reviewed",result["operation"])
                else:
                    check(result["status"]=="SUCCEEDED" and result["message"].endswith(body.decode()) and
                          body.decode() not in spoken_reply(result,result["message"]),"response")
                rows.append([mode,result["status"],len(sites)])
            with patch.object(services,"local_addresses",side_effect=[("a",),("b",)]):
                q = c.invoke("text","покажи локальный ip")
                r = c.invoke("approve",q["nonce"])
                check(r["status"]=="UNKNOWN" and not r["value"] and len(sites)==13,"interface changed")
            try:
                port.read("SHOW_IP")
            except ValueError:
                pass
            else:
                raise ValueError("unapproved route")
            check(body.decode() not in "\\n".join(h.profile.db.iterdump()),"address persisted")
            return dict(transport="synthetic",scopes=scopes,rows=rows,changed=r["status"],persisted=False)
    finally:
        h.close()


def responsiveness(app,assets):
    """Can a queued Qt callback finish while the same approved read is still waiting?"""
    import threading
    from PySide6.QtCore import QTimer
    from skynet.desk import Desktop
    from skynet.profile import token
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-pulse-"+token(),True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    view.confirm = lambda text:"wttr.in" in text
    port.options["network"] = True
    entered,pulse = threading.Event(),threading.Event()
    calls = []
    def slow(city):
        entered.set()
        calls.append([threading.current_thread()==threading.main_thread(),pulse.wait(2)])
        return "Тест температуры"
    try:
        with patch("skynet.native.weather",slow):
            q = c.invoke("text","покажи погоду в минске")
            check(q.get("code")=="windows","fixture")
            QTimer.singleShot(0,pulse.set)
            reply = view.handle(q)
            check(entered.wait(2),"missing callback")
            app.processEvents()
            if reply["status"]=="WAITING":
                check(port.background.done.wait(3),"transport timeout")
                view.poll()
            check(pulse.is_set() and view.log.toPlainText().count("Тест температуры")==1 and
                  [r[0] for r in h.profile.db.execute("SELECT state FROM external")]==["SUCCEEDED"],
                  "missing answer")
            return dict(initial=reply["status"],calls=calls)
    finally:
        pulse.set()
        view.exit()
        app.processEvents()
        h.close()


def pinned_ui(directory,revision,scenario,*args):
    """Use a separate process and only the pinned Git sources of the earlier Desktop."""
    import io
    import json
    from pathlib import Path
    import subprocess
    import sys
    import tempfile
    import zipfile
    root = Path(__file__).resolve().parents[1]
    raw = subprocess.check_output(["git","archive","--format=zip",revision,"src"],cwd=root)
    child = """
import sys,json
sys.path[:0] = sys.argv[1:4]
from PySide6.QtWidgets import QApplication
from skynet.assets import Assets
from pathlib import Path
if sys.argv[5]=="dictation":
    from dictation import trial
elif sys.argv[5]=="listening":
    from listening import trial
elif sys.argv[5]=="windows":
    from window_wait import trial
elif sys.argv[5]=="capture":
    from capture_trials import trial
elif sys.argv[5]=="examples":
    from example_trials import trial
elif sys.argv[5]=="copy":
    from copy_trials import trial
elif sys.argv[5]=="overlap":
    from overlap import trial
elif sys.argv[5]=="receipts":
    from receipts import trial
elif sys.argv[5]=="scope":
    from scope_trials import trial
elif sys.argv[5]=="revision":
    from revision_trials import trial
elif sys.argv[5]=="agenda":
    from agenda import trial
else:
    from addresses import responsiveness as trial
import skynet.desk
assert Path(skynet.desk.__file__).is_relative_to(Path(sys.argv[1]))
print(json.dumps(trial(QApplication([]),Assets(Path(sys.argv[4])),*sys.argv[6:])))
"""
    with tempfile.TemporaryDirectory(dir=directory) as work:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            archive.extractall(work)
        return json.loads(subprocess.check_output([sys.executable,"-I","-B","-X","utf8","-c",child,
            Path(work)/"src",root/"verification",directory/"deps",directory/"assets",scenario,*args],timeout=30))


def compare_ui(app,assets,directory):
    revision = "8752c7230326d54a699b4709777a809a4753c4c9"
    before = pinned_ui(directory,revision,"responsive")
    after = responsiveness(app,assets)
    check(before==dict(initial="SUCCEEDED",calls=[[True,False]]) and
          after==dict(initial="WAITING",calls=[[False,True]]),"UI comparison")
    return dict(base=revision,previous=before,current=after)


def remote_trials(app,assets,uid):
    """Qt + the real approval and broker path. Transports never reach the network."""
    import threading
    import time
    from PySide6.QtCore import QTimer
    from skynet.desk import Desktop
    rows = []
    for case in ("weather","ip","cancel","late","expire","disable","settings","failure","voice","exit","corrupt"):
        ip = case in ("ip","cancel","late","exit")
        phrase = "мой внешний ip" if ip else "покажи погоду в минске"
        secret = "8.8.8.8" if ip else "Тест температуры"
        name = "desk-io-"+case+"-"+uid
        port = Windows(assets,Understanding(),DEFAULTS.copy())
        now = [1000]
        h = Host(name,True,platform=port,clock=lambda:now[0])
        c = Console(h)
        view = Desktop(c,True)
        view.show()
        view.poller.stop()
        app.processEvents()
        port.options["network"] = True
        view.confirm = lambda text: ("api.ipify.org" if ip else "wttr.in") in text
        sent = []
        entered,released = threading.Event(),threading.Event()
        spoken = []
        view.say = lambda text:spoken.append(text)
        job = None
        def transport(*args):
            sent.append(threading.current_thread()!=threading.main_thread())
            entered.set()
            check(released.wait(5),"held read")
            if case=="failure":
                raise TimeoutError("no response")
            return secret.encode() if ip else secret
        try:
            with patch("skynet.native.weather",transport),patch.object(services,"public_response",transport):
                check(c.invoke("text","поставь таймер на одну минуту")["status"]=="SUCCEEDED","timer")
                q = c.invoke("text",phrase,"","read-id")
                view.options["spoken"] = True
                pending = view.handle(q)
                job = port.background
                check(pending["status"]=="WAITING" and job and entered.wait(2) and
                      not job.done.is_set() and view.stop_request.isVisible(),"blocking UI")
                if case not in ("weather","ip"):
                    check(c.invoke("approve",q["nonce"])["status"]=="DENIED","consent replay")
                check(h.profile.db.execute("SELECT state FROM external").fetchone()[0]=="ARMED" and
                      not port.uncertain() and not spoken,"premature")
                # The dispatch must leave the Qt event loop and local clock responsive.
                now[0] += 60
                pulses = []
                QTimer.singleShot(0,lambda:pulses.append(threading.current_thread()==threading.main_thread()))
                app.processEvents()
                view.poll()
                check(pulses==[True] and view.shown and not job.done.is_set() and not h.pending,
                      "timer starvation")
                spoken.clear()
                check("Сетевой запрос" in h.health()["summary"],"network hold")
                if case not in ("weather","ip"):
                    check(c.invoke("text","громче")["code"]=="network_busy","parallel effect")
                if case=="voice":
                    ticket = c.invoke("listen")["id"]
                    proposal = c.invoke("final",ticket,"привет")
                    check("review" in proposal,"speech proposal")
                if case=="cancel":
                    view.stop_request.click()
                    check(not view.stop_request.isEnabled() and job.cancelled.is_set(),"cancel")
                if case=="settings":
                    view.widgets["network"].setChecked(False)
                    view.save()
                    check(not view.options["network"] and job.cancelled.is_set(),"network revoked")
                if case=="disable":
                    c.invoke("disable","WEATHER")
                if case=="exit":
                    view.exit()
                    h.close()
                    check(job.cancelled.is_set(),"retired host")
                if case=="expire":
                    job.deadline = time.monotonic()-1
                    view.poll()
                    check(job.cancelled.is_set(),"delivery deadline")
                released.set()
                check(job.done.wait(3) and sent==[True],"one background read")
                if case=="late":
                    check(job.result.status.value=="SUCCEEDED","response staged")
                    view.stop_request.click()
                if case=="corrupt":
                    h.profile.db.execute("UPDATE external SET binding='different'")
                if case!="exit":
                    view.poll()
                    check(h.closed==(case=="corrupt") and not view.stop_request.isVisible(),"completion")
                if case in ("exit","corrupt"):
                    h = Host(name,platform=Windows(assets,Understanding(),DEFAULTS.copy()),clock=lambda:now[0])
                    c = Console(h)
                if case=="voice":
                    check(c.invoke("review",proposal["review"])["skill"]=="GREET","lost voice input")
                state = h.profile.db.execute("SELECT state FROM external").fetchone()[0]
                good = case in ("weather","ip","voice")
                shown = view.log.toPlainText().count(secret)
                check(state==("SUCCEEDED" if good else "UNKNOWN") and shown==int(good) and
                      bool(h.platform.uncertain())!=good and not h.pending and
                      not any(secret in row for row in h.profile.db.iterdump()),"late or lost reply")
                expected = {"weather":[secret],"ip":["Результат показан в окне помощника."]}.get(case,[])
                check(spoken==expected and not job.plan.reply and
                      c.invoke("text",phrase,"","read-id")["code"]=="consumed" and
                      sent==[True] and c.invoke("collect_background") is None,"replay")
                rows.append(dict(case=case,state=state,callbacks=len(sent),shown=shown,qt=pulses[0],
                                 timer=bool(view.shown),repeat="consumed",speech=len(spoken)))
        finally:
            released.set()
            if job:
                job.done.wait(3)
            if not view.exiting:
                view.exit()
            app.processEvents()
            h.close()
    return rows
