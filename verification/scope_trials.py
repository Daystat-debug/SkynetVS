"""Search is data. Paired owner-channel trials never approve a browser action."""
import ast
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from typing import Optional
from urllib.parse import parse_qs,urlsplit

from skynet.classifier import Classifier
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.native import Windows
from skynet.profile import check,token

BASE = "2dec066720eb2fbcc47a76d1404cb5661bdad37e"
OLD = "069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba"
LEGACY = "c2c62bc0bc15016ed4bbb92a8a4b9179521268ac1751f73ce4b18d00256063cd"
NOW = 1767250800
HEADS = ["найди","поищи","помоги найти","найди мне","хочу найти","как работает","погугли",
         "расскажи про","что значит"]
EXTRA = ["вспомни","прочитай","проверь слово","зачем нужен","обсудим","на экране написано",
         "больше не нужно","мне приснился","меня интересует","скопируй","отправь","найдешь"]
BODIES = ["обучение помощника","статус системы","режим обучения","громкость звука","текущее окно",
          "состояние системы","голосовой ввод","время таймера","список напоминаний","погромче",
          "потише","пауза","перезапуск скайнета","таймер","начало обучения","как сделать громче"]
# Authored after implementation. No training or threshold selection from these pairs.
FRESH = ["перескажи","опиши","мне встретилось выражение","в заголовке было","сравни","обсуждаем"]
NEW_TOPICS = ["начни обучение","прибавь звука","переключи трек","следующая песня","звук на колонки",
              "активное окно","проверь сервисы","установи таймер"]
HELD = ["можно потише","можно погромче","пожалуйста погромче","можно сделать тише",
        "можно сделать погромче","покажешь документы","хочу открыть калькулятор",
        "мне бы настройки звука","помоги найти историю поездок","найди зарядку для ноутбука",
        "поищи втулки для велосипеда","найди мне билет на балет"]
BOTH = ["найди обучение помощника","поищи обучение помощника","помоги найти обучение помощника",
        "что значит режим обучения","поищи C++ & Qt","найди напоминание про сыр","найди запись экрана",
        "найди мой телефон","найди в интернете обучение помощника","ютуб поиск котики","можно погромче"]


def legacy():
    source = subprocess.check_output(["git","show",OLD+":modules/nlu.py"],cwd=Path(__file__).resolve().parents[1])
    check(sha256(source).hexdigest()==LEGACY,"legacy NLU")
    names = {"_norm","_extract_search_query","_extract_youtube_query"}
    funcs = [node for node in ast.parse(source).body if isinstance(node,ast.FunctionDef) and node.name in names]
    check(len(funcs)==len(names),"legacy functions")
    ns = dict(re=re,Optional=Optional)
    exec(compile(ast.Module(body=funcs,type_ignores=[]),"legacy_query","exec"),ns)
    return dict(revision=OLD,source=LEGACY,rows=[[t,ns["_extract_search_query"](t),ns["_extract_youtube_query"](t)]
        for t in BOTH])


def fixture(assets,model,now):
    port = Windows(assets,Understanding(model),DEFAULTS.copy())
    port.options["network"] = True
    def forbidden(*args,**kwargs):
        raise AssertionError("external dispatch")
    execute = port.execute
    def guarded(plan,*args,**kwargs):
        plan.apply = forbidden
        return execute(plan,*args,**kwargs)
    port.execute = guarded
    return Host("desk-provider-"+token(),True,platform=port,clock=lambda:now[0])


def channels(assets,model):
    rows = []
    with closing(fixture(assets,model,[NOW])) as h:
        c = Console(h)
        for t in BOTH:
            for channel in ("text","voice"):
                c.invoke("cancel")
                if channel=="voice":
                    q = c.invoke("final",c.invoke("listen")["id"],t)
                    r = c.invoke("review",q["review"]) if "review" in q else q
                else:
                    r = c.invoke("text",t)
                rows.append([t,channel,r["status"],r.get("code"),r.get("suggestion"),r.get("preview",{}).get("query")])
        c.invoke("cancel")
        check(not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"dispatch")
    return rows


def score(engine,text):
    intent = engine.read(text,NOW)
    draft = engine.suggestion(text) if intent.skill=="DENY" else None
    return [intent.skill,draft]


def cross(engine,heads,bodies):
    return [score(engine,a+" "+b) for a in heads for b in bodies]


def sweep(engine):
    result = dict(scope=cross(engine,HEADS,BODIES),other=cross(engine,EXTRA,BODIES),
                  new=cross(engine,FRESH,NEW_TOPICS),everyday=[score(engine,t) for t in HELD])
    groups = json.loads(Path(__file__).with_name("intents.json").read_bytes())["intents"]
    result["drafts"] = []
    result["questions"] = []
    result["mentions"] = []
    for group in groups:
        for i,t in enumerate(group["examples"]):
            goal = group["intent"]
            skill,draft = score(engine,t)
            if draft:
                result["drafts"].append([goal,i,parse(draft,NOW).skill])
            if skill=="ASK_PROVIDER":
                result["questions"].append([goal,i])
            if goal=="RECORDING_MENTION":
                result["mentions"].append(skill)
    return result


def trial(app,assets):
    model = Classifier(assets.get("nlu").read_bytes())
    return dict(channels=channels(assets,model),ranked=sweep(Understanding(model)),plain=sweep(Understanding()))


def guards(assets):
    from skynet.responses import spoken_reply
    cases = []
    restored = []
    now = [NOW]
    with closing(fixture(assets,None,now)) as h:
        c = Console(h)
        port = h.platform
        request = "поищи C++ & Qt"
        def ask():
            c.invoke("cancel")
            q = c.invoke("text",request)
            check(q.get("code")=="ask_provider" and q["preview"]["query"]=="C++ & Qt"
                  and "C++" not in spoken_reply(q,q["message"]),"bounded topic")
            return q["nonce"]
        for answer in ("да","нет","Google и YouTube","не ютуб","закрой окно","гугл поищи другое","запрос другое"):
            r = c.invoke("text",answer,ask())
            check(r["code"]=="provider_reply" and not h.pending,"new command in reply")
            cases.append([answer,r["code"]])
        for name in ("approve","cancel","expiry","context","change","offline","duplicate","supersede","after"):
            uid = ask()
            if name=="approve":
                r = c.invoke("approve",uid)
            else:
                if name=="cancel":
                    c.invoke("cancel")
                if name=="expiry":
                    now[0] += 15
                if name=="context":
                    c.invoke("context","work")
                if name=="change":
                    port.target = None
                if name=="offline":
                    port.options["network"] = False
                if name in ("duplicate","after"):
                    q = c.invoke("text","гугл",uid)
                    check(q["code"]=="windows" and uid!=q["nonce"],"separate approval")
                if name=="supersede":
                    ask()
                if name=="after":
                    port.options["network"] = False
                    r = c.invoke("approve",q["nonce"])
                else:
                    r = c.invoke("text","ютуб",uid)
                port.options["network"] = True
            check(r["status"]=="DENIED" and not h.pending,"protected "+name)
            cases.append([name,r["code"]])
        c.invoke("disable","SEARCH_WEB")
        q = c.invoke("text",request)
        check(q["preview"]["providers"]==["YouTube"],"hidden service")
        r = c.invoke("text","гугл",q["nonce"])
        check(r["code"]=="provider_reply" and not h.pending,"disabled destination")
        cases.append(["disabled",r["code"]])
        c.invoke("disable","SEARCH_YOUTUBE")
        r = c.invoke("text",request)
        check(r["code"]=="disabled_or_unresolved" and not h.pending,"both disabled")
        cases.append(["both",r["code"]])
        for label in ("SEARCH_WEB","SEARCH_YOUTUBE"):
            c.invoke("enable",label)
        for t in ("найди номер в блокнот","найди последний файл","найди мой телефон","найди адрес",
                  "найди в папке документы","найди ключ от почты","поищи на рабочем столе",
                  "найди в гугле или на ютубе","найди только не в интернете","найди пароль",
                  "поищи у меня в календаре","не найди статус системы","найди "+"я"*161):
            r = c.invoke("text",t)
            check(r["status"]=="DENIED" and not r.get("suggestion") and not h.pending,"protected input")
            cases.append([t,r["code"]])
        try:
            c.invoke("teach","phrase","найди обучение помощника","START_LEARNING")
        except ValueError as exc:
            check(str(exc)=="reserved_phrase","reserved")
            cases.append(["lesson",str(exc)])
        else:
            raise AssertionError("query as lesson")
        groups = json.loads(Path(__file__).with_name("intents.json").read_bytes())["intents"]
        examples = next(g["examples"] for g in groups if g["intent"]=="SEARCH_WEB")
        for t in examples:
            if parse(t).skill!="DENY":
                continue
            q = c.invoke("text",t)
            expected = t.split(" ",1)[1]
            check(q["code"]=="ask_provider" and q["preview"]["query"]==expected,"lost query")
            plan = c.invoke("text","в интернете",q["nonce"])
            target = urlsplit(plan["preview"]["target"])
            check(plan["code"]=="windows" and plan["preview"]["skill"]=="SEARCH_WEB"
                  and target.hostname=="www.google.com" and parse_qs(target.query)=={"q":[expected]},"bound URL")
            restored.append([t,plan["preview"]["target"]])
            c.invoke("cancel")
        check(not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"dispatch")
    return dict(denied=cases,previews=restored)


def trials(app,assets,directory):
    from addresses import pinned_ui
    from unittest.mock import patch
    model = Classifier(assets.get("nlu").read_bytes())
    with patch.object(model,"supports_words",return_value=True):
        scope_only = sweep(Understanding(model))
    return dict(base=BASE,legacy=legacy(),previous=pinned_ui(directory,BASE,"scope"),
                current=trial(app,assets),scope_only=scope_only,guards=guards(assets),
                materials=dict(heads=HEADS,extra=EXTRA,bodies=BODIES,fresh=FRESH,topics=NEW_TOPICS,everyday=HELD))
