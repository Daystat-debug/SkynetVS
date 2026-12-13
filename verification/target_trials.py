"""Open target selection checks. No devices, external requests or approval of effects."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
os.environ["QT_QPA_PLATFORM"]="offscreen"
from PySide6.QtWidgets import QApplication
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.desk import Desktop,DEFAULTS
from skynet.dialogue import Argument
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.profile import LAB,check
from skynet.native import Windows,Plan
from skynet.targets import sites
from skynet.voice import pcm


def corpus(model):
    labels = {"APP":"OPEN_APP","SITE":"OPEN_URL","FOLDER":"OPEN_FOLDER","SETTINGS":"OPEN_SETTINGS"}
    catalog = json.loads((ROOT/"src/skynet/entities.json").read_bytes())
    ranked,plain = Understanding(model),Understanding()
    rows = []
    for kind,items in catalog.items():
        for obj in items:
            title,code = obj["title"],obj["code"]
            goal = labels[kind]
            command = "открой "+title
            expected = parse(command)
            check((expected.skill,expected.value)==(goal,code),"canonical command")
            for prefix in ("откроешь ","можно открыть ","хочу открыть ","открой-ка ","мне нужно открыть ",
                           "покажешь ","можно мне ","мне бы "):
                text = prefix+title
                check(parse(text).skill=="DENY","question routed directly")
                drafts = [engine.draft(text) for engine in (plain,ranked)]
                check(all(s is None or s==command and parse(s)==expected for s in drafts),"wrong draft")
                label = ranked.confident()
                rows.append([text,goal,code,label,*drafts])
    return rows


def pairs(view):
    speech = view.speech
    speech.load("small")
    cases = [("Открой сайт","Гитхаб","OPEN_URL","github"),
             ("Открой сайт","Ютуб","OPEN_URL","youtube"),
             ("Открой папку","Загрузки","OPEN_FOLDER","downloads"),
             ("Открой приложение","Блокнот","OPEN_APP","notepad"),
             ("Открой раздел настроек","Звук","OPEN_SETTINGS","sound"),
             ("Установи громкость","Сорок два процента","SET_VOLUME","42"),
             ("Открой программу","Калькулятор","OPEN_APP","calc")]
    rows = []
    for voice in ("irina","pavel"):
        cache = {}
        for a,b,skill,goal in cases:
            for t in (a,b):
                if t not in cache:
                    w = speech.render(t,voice,100)
                    cache[t] = [speech.transcribe(pcm(w)),hashlib.sha256(w).hexdigest()]
            first = parse(cache[a][0])
            answer = Argument(skill,0).fill(cache[b][0])
            ok = first.skill==skill and not first.value
            check(first.skill=="DENY" or ok,"wrong question")
            check(not answer or (answer.skill,answer.value)==(skill,goal),"wrong reply")
            rows.append(dict(voice=voice,prompt=a,reply=b,expected=[skill,goal],first=cache[a],second=cache[b],
                             question=ok,argument=bool(answer),both=ok and bool(answer)))
    return rows


def address_audio(view):
    """Report every parse, even a wrong scope. Do not send it to the executor."""
    cases = [("Мой ай пи","local"),("Покажи локальный ай пи","local"),
             ("Мой внешний ай пи","public"),("Скажи публичный ай пи адрес","public"),
             ("Не показывай внешний ай пи","deny"),("Мой внешний или локальный ай пи","deny"),
             ("Он сказал покажи внешний ай пи","deny"),("Не говори мой ай пи","deny")]
    rows = []
    for voice in ("irina","pavel"):
        for phrase,scope in cases:
            def route(text):
                intent = parse(text)
                return intent.value if intent.skill=="SHOW_IP" else ("deny" if intent.skill=="DENY" else intent.skill)
            check(route(phrase)==scope,"address text reference")
            wav = view.speech.render(phrase,voice,100)
            transcript = view.speech.transcribe(pcm(wav))
            rows.append([voice,phrase,scope,hashlib.sha256(wav).hexdigest(),transcript,route(transcript)])
    return rows


def questions(c,now):
    h = c.host
    port = h.platform
    actions = []
    def trap(skill,value,op):
        return Plan(skill,value,value,lambda:True,lambda:actions.append(skill),lambda:False)
    rows = []
    cases = [("открой сайт","гитхаб","OPEN_URL","github"),
             ("открой папку","загрузки","OPEN_FOLDER","downloads"),
             ("открой раздел настроек","экран","OPEN_SETTINGS","display"),
             ("открой приложение","браузер","OPEN_APP","chrome"),
             ("закрой программу","калькулятор","CLOSE_APP","calc"),
             ("установи громкость","на тридцать два процента","SET_VOLUME","32")]
    class Program:
        def __init__(self,code,pin):
            self.code = self.caption = code
        def binding(self):
            return self.code
        def start(self,*args):
            actions.append(self.code)
        def verified(self):
            return False
    no_window = c.invoke("text","закрой программу")
    check(no_window["code"]=="select_target" and not h.pending,"no window")
    close = dict(missing=no_window["code"])
    with (patch.object(port,"plan",side_effect=trap),patch.object(port,"last_open",("chrome",[])),
          patch("skynet.applications.Launch",Program)):
        for prompt,reply,skill,value in cases:
            def ask():
                q = c.invoke("text",prompt)
                check(q.get("code")=="ask_target" and q["preview"]["skill"]==skill,"missing argument")
                return q["nonce"]
            token = ask()
            r = c.invoke("text",reply,token)
            expected = value
            if skill=="CLOSE_APP":
                check(r["code"]=="select_target" and not h.pending and not port.background,"unbound close")
                close["unbound"] = r["code"]
                target = [0,0,0,"fixture","calc"]
                with (patch.object(port,"last_open",("calc",target)),patch("skynet.win32.same",return_value=True),
                      patch.object(port,"caption",return_value="fixture"),
                      patch("skynet.applications.close_allowed",return_value="calc.exe") as inspected,
                      patch("skynet.win32.msg") as sent):
                    token = ask()
                    r = c.invoke("text",reply,token)
                    check(r["code"]=="close_lookup" and not h.pending and port.background.done.wait(5),"close preparation")
                    close["lookup"] = r["code"]
                    r = c.invoke("collect_background")
                    inspected.assert_called_once_with(target,"calc",None)
                    expected = "Окно приложения\nfixture\ncalc.exe"
                    close["preview"] = r["preview"]["target"]
                    check(not sent.called,"early close")
            if skill=="OPEN_APP":
                check(r.get("code")=="launch_lookup" and not h.pending and port.background.done.wait(5),"prepare")
                r = c.invoke("collect_background")
            check(r.get("code")=="windows" and r["nonce"]!=token and
                  (r["preview"]["skill"],r["preview"]["target"])==(skill,expected),"confirmation")
            c.invoke("cancel")
            check(c.invoke("approve",r["nonce"])["status"]=="DENIED","cancelled")
            checks = {}
            for invalid in ("да","нет","открой блокнот","ютуб или гугл","пример "+reply,
                            "не "+reply,"потом "+reply,reply+" и закрой окно","101 процент"):
                checks[invalid] = c.invoke("text",invalid,ask())["code"]
                check(checks[invalid]=="target_reply" and not h.pending,"unexpected argument")
            token = ask()
            port.generation += 1
            checks["changed"] = c.invoke("text",reply,token)["code"]
            token = ask()
            now[0] += 15
            checks["late"] = c.invoke("text",reply,token)["code"]
            token = ask()
            checks["approval"] = c.invoke("approve",token)["code"]
            checks["replay"] = c.invoke("text",reply,token)["code"]
            check([checks[k] for k in ("changed","late","approval","replay")]==
                  ["stale_target","expired_or_untrusted","not_confirmation","expired_or_untrusted"],"boundary")
            rows.append([prompt,reply,skill,value,checks])
    check(not actions,"unexpected dispatch")
    return rows,close


def domains(view,now):
    c = view.client
    port = c.host.platform
    view.select(3)
    failed = []
    for raw in ("localhost","a.local","127.0.0.1","https://example.com","*.example.com","one..example",
                "x.example:443","a.example/b","a@b.example","xn--ov.example","а.example","-a.example",
                "a.example?b","a.example#b","x.example "*17):
        try:
            sites(raw)
        except ValueError:
            failed.append(raw)
        else:
            raise ValueError("unapproved address")
    view.widgets["network"].setChecked(True)
    view.sites.setText("*.example.com")
    view.save()
    check(not view.options["network"] and not port.sites,"invalid settings")
    view.sites.setText("Example.com docs.example.com")
    view.save()
    check(port.sites=={"example.com","docs.example.com"} and
          b"example.com" not in (c.host.profile.path/"settings.json").read_bytes(),"volatile sites")
    rows,close = questions(c,now)
    for t in ("открой example.com","открой сайт docs точка example точка com"):
        r = c.invoke("text",t)
        host = r["preview"]["target"]
        check(host==("https://example.com" if t.endswith(".com") else "https://docs.example.com"),"exact host")
        c.invoke("cancel")
    for t in ("открой другой сайт example.com","открой сайт не example.com","открой другой.example.com",
              "открой other.example.com","открой example.com.evil.example","открой example.com:443",
              "открой сайт example.com и запусти калькулятор","открой сайт example.com/путь"):
        check(c.invoke("text",t)["status"]=="DENIED","outside sites")
    q = c.invoke("text","открой сайт")
    r = c.invoke("text","example.com",q["nonce"])
    check(r["preview"]["target"]=="https://example.com","two turns")
    port.sites = frozenset()
    with patch("os.startfile") as invoke:
        check(c.invoke("approve",r["nonce"])["code"]=="stale_target" and not invoke.called,"revocation")
    view.widgets["network"].setChecked(False)
    view.save()
    check(not port.sites and not view.sites.text(),"reset")
    return dict(refused=failed,revoked=True,questions=rows,close=close)


def main():
    stand,uid = Path(sys.argv[1]),sys.argv[2]
    check(stand.is_relative_to(LAB) and stand.resolve()==stand,"stand")
    app = QApplication([])
    assets = Assets(stand/"assets")
    model = Classifier(assets.get("nlu").read_bytes())
    port = Windows(assets,Understanding(model),DEFAULTS.copy())
    now = [int(time.time())]
    h = Host("desk-goal-"+uid,True,clock=lambda:now[0],platform=port)
    try:
        view = Desktop(Console(h),True)
        view.show()
        app.processEvents()
        try:
            report = domains(view,now)
            report["catalogue"] = corpus(model)
            for engine in (Understanding(model),Understanding()):
                port.language = engine
                view.text.clear()
                view.send("Откроешь калькулятор?",typed=True)
                check(view.draft=="открой калькулятор" and not h.pending,"draft only")
                view.copy_draft()
                check(view.text.text()=="открой калькулятор" and not h.pending,"manual transfer")
            report["audio"] = pairs(view)
            report["address_audio"] = address_audio(view)
            report["external"] = h.profile.db.execute("SELECT COUNT(*) FROM external").fetchone()[0]
            check(not report["external"],"unexpected Windows operation")
        finally:
            view.exit()
            app.processEvents()
    finally:
        h.close()
    dest = stand/("targets-"+uid+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(dest)


if __name__=="__main__":
    main()
