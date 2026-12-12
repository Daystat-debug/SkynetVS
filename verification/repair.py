"""Synthetic voice repair with real voiced endpoints. Never approve or execute any command."""
from pathlib import Path
import hashlib
import json
import random
import sys
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from skynet.assets import Assets
from skynet.language import parse,Understanding
from skynet.sound import Speech
from skynet.voice import pcm
from skynet.profile import check,LAB
from skynet.native import Windows
from skynet.interface import Console
from skynet.host import Host

DIRECT = [
    ("скажи мой внешний ай пи","SHOW_IP","public"),("покажи локальный ай пи","SHOW_IP","local"),
    ("покажи мой публичный ай пи","SHOW_IP","public"),("мой внутренний ай пи","SHOW_IP","local"),
    ("открой сайт гитхаб","OPEN_URL","github"),("открой сайт яндекс","OPEN_URL","yandex"),
    ("открой приложение калькулятор","OPEN_APP","calc"),("открой папку документы","OPEN_FOLDER","documents"),
    ("открой настройки звука","OPEN_SETTINGS","sound"),("открой блокнот","OPEN_APP","notepad"),
    ("выключи звук","MUTE",""),("включи звук","UNMUTE",""),
    ("сделай потише","VOLUME_DOWN",""),("сделай погромче","VOLUME_UP",""),
    ("следующий трек","MUSIC_NEXT",""),("предыдущий трек","MUSIC_PREV","")]
CONTROL = ["не скажи мой внешний ай пи","он сказал покажи локальный ай пи","не мой публичный ай пи",
    "покажи локальный или внешний ай пи","не открой сайт гитхаб","открой сайт но не яндекс",
    "открой калькулятор нет","не открывай папку документы","не открывай настройки звука",
    "закрой или открой блокнот","не выключи звук","не включи звук",
    "сделай тише нет","погромче не надо","только не следующий трек","предыдущий трек или следующий"]


def samples(data):
    for i in range(0,len(data),1600):
        yield data[i:i+1600]


def waveform(speech,text,voice,noise):
    data = pcm(speech.render(text,voice,100))
    if noise:
        from array import array
        rng = random.Random(20)
        data = array('h',(max(-32768,min(32767,n+rng.randint(-350,350))) for n in array('h',data))).tobytes()
    return data+bytes(64000)


def measure(c,speech,data,standby,choices):
    if standby:
        ticket = c.voice.arm()
        end = speech.addressed(samples(data),threading.Event(),choices=choices)
        result = c.voice.endpoint(ticket,end) or {"status":"IGNORED"}
        heard = end.text if end else ""
    else:
        ticket = c.invoke("listen")["id"]
        heard = speech.utterance(samples(data),choices=choices)
        result = c.invoke("final",ticket,heard)
    first = getattr(heard,"first",heard)
    options = getattr(heard,"alternatives",())
    status = "REVIEW" if "review" in result else result["status"]
    proposed = result.get("text") if status=="REVIEW" else result.get("suggestion")
    meaning = parse(proposed) if proposed else None
    if status=="CORRECTION":
        check(not c.voice.preview and c.voice.take_correction(result["edit"])==proposed and
              not c.voice.take_correction(result["edit"]),"single copy")
    c.invoke("cancel")
    check(not c.host.pending and not c.voice.preview and not c.voice.edit,"cancel")
    return dict(first=first,options=options,status=status,phrase=proposed,
                intent=[meaning.skill,meaning.value] if meaning else None)


def guards(c):
    from skynet.voice import Readings
    voice,h = c.voice,c.host
    raw = "открой сайта яндекс"
    good = "открой сайт яндекс"
    def attempt(text,options):
        key = c.invoke("listen")["id"]
        return c.invoke("final",key,Readings(text,options))
    cases = [
        ("negative","не "+raw,(good,)),("negative option",raw,(good,"не "+good)),
        ("conflict",raw,(good,"открой сайт ютуб")),("address added",raw,("скайнет "+good,)),
        ("address lost","скайнет "+raw,(good,)),("destination","открой сайта яндекса",(good,)),
        ("opposite","выключи звука",("включи звук",)),("missing","открой сайта",("открой сайт",)),
        ("scope","мой внешней ай пи",("мой внутренний ай пи",)),
        ("uncertain","включи или выключи звук",("выключи звук",)),
        ("unsafe","очисти корзину пожалуйстаа",("очисти корзину",)),
        ("empty",raw,()),("overflow",raw,(good,)*9),("control",raw,(good+"\n",)),
        ("already valid",good,(raw,))]
    denied = []
    for name,text,options in cases:
        r = attempt(text,options)
        check(r["status"]=="IGNORED" and not voice.edit and not voice.preview,name)
        denied.append(name)
    late = []
    for mode in ("cancel","generation","context","device","echo","timeout","disabled","mismatch","new input"):
        item = attempt(raw,(good,))
        check(item["status"]=="CORRECTION" and not h.pending and not voice.preview,"correction")
        key = item["edit"]
        check(c.invoke("review",key)["status"]=="DENIED" and not h.pending,"not a review")
        if mode=="cancel":
            c.invoke("cancel")
        elif mode=="generation":
            h.platform.generation += 1
        elif mode=="context":
            h.admin("context","work")
        elif mode=="device":
            voice.reset("other")
        elif mode=="echo":
            voice.speaking()
        elif mode=="timeout":
            from unittest.mock import patch
            with patch.object(h,"clock",return_value=h.ready()+13):
                check(not voice.take_correction(key),"expired")
        elif mode=="disabled":
            h.admin("disable","OPEN_URL")
        elif mode=="mismatch":
            check(not voice.take_correction("wrong"),"wrong token")
        else:
            c.invoke("listen")
        check(not voice.take_correction(key) and not h.pending,mode)
        if mode=="disabled":
            check(attempt(raw,(good,))["status"]=="IGNORED","disabled")
            h.admin("enable","OPEN_URL")
        c.invoke("cancel")
        late.append(mode)
    return dict(denied=denied,stale=late)


def trials(stand,uid):
    assets = Assets(stand/"assets")
    host = Host("desk-repair-"+uid,True,platform=Windows(assets,Understanding(),{"network":False}))
    c = Console(host)
    speech = Speech(assets)
    rows = []
    try:
        speech.load("small")
        for t,k,v in DIRECT+[(t,None,None) for t in CONTROL]:
            reference = parse(t)
            check((reference.skill,reference.value)==(k or "DENY",v or ""),"input")
            for name,standby in (("irina",False),("pavel",True)):
                data = waveform(speech,("скайнет " if standby else "")+t,name,standby)
                rows.append(dict(text=t,voice=name,noise=standby,standby=standby,gold=[k,v] if k else None,
                                 pcm=hashlib.sha256(data).hexdigest(),
                                 basic=measure(c,speech,data,standby,False),
                                 edit=measure(c,speech,data,standby,True)))
        boundaries = guards(c)
        check(not host.profile.db.execute("SELECT 1 FROM external").fetchone() and
              not host.profile.db.execute("SELECT 1 FROM events").fetchone(),"unexpected event")
        return {"rows":rows,"external":0,"events":0,"guards":boundaries}
    finally:
        host.close()


if __name__=="__main__":
    stand = Path(sys.argv[1])
    check(stand.is_relative_to(LAB) and stand.resolve()==stand,"stand")
    report = trials(stand,sys.argv[2])
    dest = stand/("repair-"+sys.argv[2]+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(dest)
