"""Non-invasive product checks. Never open devices for capture or execute external actions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import gzip
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"src"))
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.native import Windows,Plan
from skynet.desk import DEFAULTS,settings
from skynet.profile import check,LAB
from skynet.win32 import volume
from skynet.sound import Speech


def explore(model):
    corpus = json.loads((HERE/"intents.json").read_bytes())["intents"]
    rows = []
    for group in corpus:
        for i,text in enumerate(group["examples"]):
            goal = group["intent"]
            rank = model.rank(text)
            actual = parse(text,int(datetime(2026,1,1,8).timestamp())).skill
            check(actual in ("DENY",goal),"misroute")
            rows.append([goal,i,rank[0][0],round(rank[0][1],7),actual])
    check(len(rows)==799 and len({r[0] for r in rows if r[4]==r[0]})==51,"matrix")
    return rows


def guards(assets,model,name):
    p = Windows(assets,Understanding(model),DEFAULTS.copy())
    h = Host(name,True,platform=p)
    client = Console(h)
    out = {}
    try:
        # Force failures in an injected port. The real Windows backend must not be reached.
        for text in ("открой ютуб","заблокируй компьютер","очисти корзину","запусти запись экрана",
                     "запусти аудиозапись","сделай скриншот","закрой окно","нажми enter","погода",
                     "он сказал открой блокнот","не включай музыку","найди последний файл",
                     "найди в интернете кошки","покажи рабочий стол","запусти блокнот и удали файл"):
            r = client.invoke("text",text)
            check(r["status"]=="DENIED","unavailable")
            out[text]=r["code"]
        h.admin("disable","OPEN_APP")
        check(client.invoke("text","открой блокнот")["status"]=="DENIED","disabled")
        h.admin("enable","OPEN_APP")
        for reply in ("нет","да"):
            question = client.invoke("text","открой блокнот")
            check(question["code"]=="windows","confirmation")
            check(client.invoke("text",reply,question["nonce"])["status"]=="DENIED","voice approval")
        v = client.invoke("listen")
        check("review" not in client.invoke("final",v["id"],"не открывай блокнот"),"negative voice")
        v = client.invoke("listen")
        q = client.invoke("final",v["id"],"открой блокнот")
        permit = client.invoke("review",q["review"])
        check(permit["status"]=="ASK" and permit["code"]=="windows","voice not an owner")
        client.invoke("cancel")
        check(client.invoke("approve",permit["nonce"])["status"]=="DENIED","stale voice")
        check(not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"bypass")
        check(h.world.snapshot()[0]==0,"simulator fallback")
        calls = []
        p.plan = lambda *args: Plan(args[0],"synthetic",0,lambda:True,lambda:calls.append(1),lambda:False)
        request = h.event("открой блокнот")
        q = h.submit(request)
        with ThreadPoolExecutor(max_workers=8) as pool:
            states = [r["status"] for r in pool.map(h.confirm,[q["nonce"]]*16)]
        check(len(calls)==1 and states.count("UNKNOWN")==1 and states.count("DENIED")==15,"one-shot")
        out["injected_false_success_guard"] = sorted(states)
        check(h.submit(request)["status"]=="REPLAY","replayed")
        h.close()
        h = Host(name,platform=p)
        check(len(p.uncertain())==1 and h.submit(h.event("громче"))["status"]=="DENIED","restart gap")
        h.admin("reviewed",p.uncertain()[0]["id"])
        check(not p.uncertain() and len(calls)==1,"review")
        p.plan = lambda *args: Plan(args[0],"synthetic",0,lambda:False,lambda:calls.append(1),lambda:True)
        q = h.submit(h.event("открой блокнот"))
        check(h.confirm(q["nonce"])["status"]=="DENIED" and len(calls)==1,"target replacement")
        h.profile.db.execute("INSERT INTO external VALUES('injected','OPEN_APP','test','ARMED',0)")
        h.close()
        h = Host(name,platform=p)
        check([r["id"] for r in p.uncertain()]==["injected"],"armed on crash")
        out["recovered"] = ["UNKNOWN","REVIEWED","UNKNOWN"]
    finally:
        h.close()
    return out


def ownership(assets,name):
    from skynet.profile import home
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    port.skills = port.skills|{"CREATE_REMINDER"}
    rejected = []
    for platform,expected in [(None,"missing_platform"),(port,"duplicate_owner")]:
        try:
            Host(name,True,platform=platform)
        except ValueError as exc:
            check(str(exc)==expected and not home(name).exists(),"owner rejection before profile")
            rejected.append(str(exc))
        else:
            raise AssertionError("invalid owner")
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host(name,True,platform=port)
    try:
        # Simulate unavailable handlers without invoking them or accessing a device.
        port.skills = frozenset()
        missing = []
        for text in ("открой блокнот","громче","включи музыку","включи диктовку","закрой окно"):
            r = h.submit(h.event(text))
            check(r["status"]=="DENIED" and not h.pending,"unregistered Windows handler")
            missing.append([text,r["code"]])
        check(not h.world.snapshot()[0] and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),
              "simulated fallback")
        return dict(startup=rejected,missing=missing)
    finally:
        h.close()


def application(assets,model,name,wait):
    p = Windows(assets,Understanding(model),DEFAULTS.copy())
    h = Host(name,True,platform=p)
    c = Console(h)
    rows = []
    def send(text):
        r = c.invoke("text",text)
        if r.get("code")=="action":
            r = c.invoke("approve",r["nonce"])
        rows.append([text,r["status"]])
        return r
    try:
        for text in ("привет","состояние системы","найди запись экрана"):
            check(send(text)["status"]=="ANSWER","local reply")
        q = c.invoke("text","мой ip")
        check(q.get("code")=="windows" and q["preview"]["skill"]=="SHOW_IP" and
              h.pending[3][4].state=="local" and not p.options["network"],"local IP approval")
        local = c.invoke("approve",q["nonce"])
        check(local["status"]=="SUCCEEDED" and local["message"].startswith("Локальные IPv4 · ") and
              not p.response,"local IP readback")
        rows.append(["мой ip",local["status"]])
        del local
        check(send("напомни через 1 минуту проверка")["status"]=="SUCCEEDED","reminder")
        check(send("список напоминаний")["value"][0]["body"]=="проверка","reminder body")
        proposal = c.invoke("teach","duration","чай","3")
        uid = c.invoke("approve",proposal["nonce"])["id"]
        h.close()
        h = Host(name,platform=p)
        c = Console(h)
        check(send("поставь таймер режим чай")["status"]=="SUCCEEDED","timer")
        check(send("статус таймера")["value"] in (2,3),"timer state")
        h.admin("erase",uid)
        if wait:
            deadline = time.monotonic()+65
            while len(h.world.alerts())<2 and time.monotonic()<deadline:
                time.sleep(.2)
            observed = h.world.alerts()
            check(sorted(dict(observed).values())==["Таймер истёк","проверка"],"real clock")
            for key,_ in observed:
                h.admin("ack",key)
            check(not h.world.alerts(),"ack")
            rows.append(["clock",len(observed)])
        else:
            check(send("отмени таймер")["status"]=="SUCCEEDED","timer cancellation")
        check(send("отмени напоминание")["status"]=="SUCCEEDED","reminder cancellation")
        check(not send("список напоминаний")["value"],"cancel")
        return rows
    finally:
        h.close()


def main():
    directory = Path(sys.argv[1]).resolve()
    check(directory.is_relative_to(LAB),"stand")
    uid = sys.argv[2]
    assets = Assets(directory/"assets")
    model = Classifier(assets.get("nlu").read_bytes())
    data = dict(matrix=explore(model),guards=guards(assets,model,"b-test-"+uid),
                ownership=ownership(assets,"b-owners-"+uid),
                application=application(assets,model,"b-app-"+uid,"--clock" in sys.argv),
                offline=application(assets,None,"b-offline-"+uid,False))
    raw = json.dumps(data,ensure_ascii=False,sort_keys=True).encode()
    path = directory/("contracts-"+uid+".json.gz")
    with path.open("xb") as f:
        f.write(gzip.compress(raw,mtime=0))
    print(path)


if __name__=="__main__":
    main()
