"""Fault and proof injections. No invocation of an installed app."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace, asdict
from unittest.mock import patch
import sys

from study import HERE, pilot, predict, require, CATALOG, Input, Frame, analyze, Pending
from skynet_nlu import decode
from skynet_nlu.policy import verify
from skynet_nlu.arguments import Proof, Span


def attacks(w):
    log = {}
    def rejected(name,x,p):
        d = verify(x,p)
        require(not d.effect and not d.question,name)
        log[name] = dict(input=asdict(x),proof=asdict(p),decision=asdict(d))

    x = Input("блокнот а не калькулятор открой",CATALOG)
    p = analyze(x).options[0]
    with patch.object(decode,"rules",side_effect=AssertionError), patch.object(
            decode,"parts",side_effect=AssertionError):
        require(verify(x,p).effect==("OPEN_APP","notepad"),"independent policy")
    for key,bad in {
        "head":replace(p,head=2),
        "drop":replace(p,avoid=None,frame=replace(p.frame,exclude=None)),
        "swap":replace(p,goal=p.avoid,avoid=p.goal,frame=Frame("request","OPEN_APP","calc","notepad")),
        "foreign":replace(p,frame=replace(p.frame,target="chrome")),
        "span":replace(p,goal=replace(p.goal,end=3)),
        "action":replace(p,frame=replace(p.frame,skill="CLOSE_APP")),
    }.items():
        rejected(key,x,bad)
    for k,v in (("mode","dictation"),("epoch",0),("session",""),("event",""),
                ("variants",("не открывай блокнот",)),("catalog",CATALOG+(("блокнот","other"),))):
        rejected(k,replace(x,**{k:v}),p)
    for tail in (" не надо"," завтра"," и закрой хром","?"," нельзя"," если получится"," "*256):
        rejected("tail"+str(len(log)),replace(x,text=x.text+tail),p)
    for text,i,j in [("не открой блокнот",1,2),("открой не блокнот",0,2),
                     ("открой браузер",0,1),("он просил открой блокнот",2,3),
                     ("открыть блокнот",0,1),("закрой открой блокнот",1,2)]:
        rejected(text,Input(text,CATALOG),Proof(Frame("request","OPEN_APP","notepad"),
                                               i,Span(j,j+1,"app",("notepad",))))
    z = Input("таймер установи на час и 4 минуты")
    timer = analyze(z).options[0]
    for v in (0,64,True,3600,240,86401):
        rejected("sum"+str(v),z,replace(timer,frame=replace(timer.frame,target=v),
                                         goal=replace(timer.goal,values=(v,))))
    q = Input("открой браузер",CATALOG)
    proof = analyze(q).options[0]
    reply = replace(q,text="эдж",event="answer")
    for k,v in (("session","x"),("epoch",2),("mode","dictation"),("event",q.event),("catalog",()),
                ("variants",("хром",)),("text","пейнт"),("text","отмена"),("text","закрой эдж"),
                ("key","another"),("time",15)):
        pending = Pending(q,proof,"q",0)
        a = pending.answer(reply if k in ("key","time") else replace(reply,**{k:v}),
                           v if k=="key" else "q",v if k=="time" else 1)
        require(not a.effect and pending.answer(reply,"q",1).reason=="consumed",k)
        log["reply"+str(len(log))] = [k,v,asdict(a)]
    pending = Pending(q,proof,"q",0)
    with ThreadPoolExecutor(8) as pool:
        race = list(pool.map(lambda i:pending.answer(reply,"q",1),range(32)))
    require(sum(bool(d.effect) for d in race)==1,"concurrent")
    log["race"] = sorted(d.reason for d in race)
    for text in ("не на три, на две минуты","четыре минуты","на час","минут не надо","отмени таймер"):
        r = predict(Input("установи таймер на восемь"),text,"rules")
        require(r["question"]=="unit" and not r["effect"],text)
        log[text] = r
    for source,disabled in [("rules","learned"),("uncalibrated","rules")]:
        with patch.object(decode,disabled,side_effect=AssertionError):
            log["without_"+disabled] = [predict(t["obs"],t["reply"],source,w)
                                        for t in pilot.tasks("probe")]
    for name in ("heads","edges"):
        log["remove_"+name] = [predict(t["obs"],t["reply"],"uncalibrated",{**w,name:{}})
                               for t in pilot.tasks("probe")]
    for text,effect in (
        ("откроем дискорд",None), ("давай откроем дискорд",["OPEN_APP","discord"]),
        ("откроем дискорд завтра",None), ("давайте не откроем дискорд",None),
        ("давайте откроем дискорд и хром",None), ("поставим таймер на 4 часа",None),
        ("давай поставим таймер на 4 часа",["SET_TIMER",14400]),
        ("не запускай-ка проводник",None), ("запусти-ка проводник",["OPEN_APP","explorer"]),
        ("завершите работу программы хром",["CLOSE_APP","chrome"]),
        ("не завершайте работу программы хром",None), ("отсчитай мне час с четвертью",["SET_TIMER",4500]),
        ("сейчас таймер на 3 минуты нужен",None), ("поставь не сейчас таймер на час",None),
        ("таймер на час с половиной и 2 часа",None), ("мне нужно запустить хром",None)):
        a = predict(Input(text,CATALOG),"","rules")
        require(a["effect"]==effect and not a["question"],text)
        log[text] = a
    return log


BRIDGE = [
    ("на семь секунд не ставь таймер","",""),
    ("таймер поставь на девять","минут",""),
    ("таймер сбрось","",""),
    ("на восемь минут поставьте таймер","","silent"),
    ("поставь таймер на 20 секунд","",""),
]


def bridge(path):
    sys.path.insert(0,str(HERE.parent/"architecture_a2"))
    from bench import Rig
    path.mkdir()
    rig = Rig(path,create=True)
    records = []
    try:
        for i,(text,reply,fault) in enumerate(BRIDGE):
            p = predict(Input(text,CATALOG,event=str(i)),reply,"rules")
            entry = dict(first=p["first"],proposal=p,before=rig.snapshot())
            if p["effect"]:
                skill,v = p["effect"]
                require(skill in ("SET_TIMER","CANCEL_TIMER"),"timer only")
                cmd = "отмени таймер" if skill=="CANCEL_TIMER" else f"поставь таймер на {v} секунд"
                entry["turn"] = rig.execute(i,dict(cmd="send",text=cmd,fault=fault))
                entry["duplicate"] = rig.execute(i,dict(cmd="duplicate"))
            entry["after"] = rig.snapshot()
            records.append(entry)
    finally:
        rig.app.close()
    return records


def verify_bridge(rows):
    from tools.architecture_a3r.check import inspect_device
    inspect_device(rows)
    for i,((text,reply,fault),r) in enumerate(zip(BRIDGE,rows,strict=True)):
        p = predict(Input(text,CATALOG,event=str(i)),reply,"rules")
        require(p["effect"]==[None,["SET_TIMER",540],["CANCEL_TIMER",None],
                              ["SET_TIMER",480],["SET_TIMER",20]][i],"effect")
        from study import old
        require(old.encode(p)==old.encode(r["proposal"]) and r["first"]==r["proposal"]["first"],"link")
