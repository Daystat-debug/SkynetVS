"""R24. Inject final transcripts only. Never load a recognizer, open devices or approve a plan."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from unittest.mock import Mock,patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"src"),str(HERE)]
os.environ["GIT_NO_LAZY_FETCH"] = "1"
from skynet import language,profile
from skynet.assets import Assets,sha
from skynet.classifier import Classifier
from skynet.host import Host
from skynet.interface import Console
from skynet.native import Windows,Plan
from skynet.profile import check
from skynet.voice import Endpoint,address
from skynet.vosk_pack import local
from legacy_forms import exact,RELEASE

E = HERE.parent/"docs/desktop/evidence"
BASE = "f4039d9327eeb04e608414658f716a4b52ed0332"
NOW = 1777770000

# Expected values are independent of the parser. Keep literal queries distinct from normalized slots.
SLOTS = [
    ("громкость 50","SET_VOLUME","50"),
    ("поставь звук на 30","SET_VOLUME","30"),
    ("установи громкость 80","SET_VOLUME","80"),
    ("поставь таймер на 30 секунд","SET_TIMER","поставь таймер на 30 секунд"),
    ("таймер на 5 минут","SET_TIMER","поставь таймер на 300 секунд"),
    ("запусти таймер на 1 час 20 минут","SET_TIMER","поставь таймер на 4800 секунд"),
    ("поставь громкость на тридцать семь процентов","SET_VOLUME","37"),
    ("заведи таймер на две минуты и семнадцать секунд","SET_TIMER","поставь таймер на 137 секунд"),
    ("погугли Кварц-17 и лёд","SEARCH_WEB","Кварц-17 и лёд"),
    ("найди на ютубе Вид из окна 2026","SEARCH_YOUTUBE","Вид из окна 2026"),
    ("напомни через 17 минут проверить маяк","CREATE_REMINDER",f"@{NOW+1020} проверить маяк"),
    ("напомни через две минуты сверить архив","CREATE_REMINDER",f"@{NOW+120} сверить архив"),
]


def read(name):
    return json.loads((E/(name+".json")).read_bytes())


def cases(rules):
    forms = read("forms")["rows"]
    values = {text:old[1] for text,_,old,_ in forms}
    check(values.keys()==rules.keys(),"legacy coverage")
    for text,expected,old,_ in forms:
        check(rules[text]==expected,"legacy label")
        yield "exact",text,*old[:2]
        yield "negated","не "+text,"DENY",""
    for _,text,goal,heard,observed,_,_ in read("dictation")["commands"]:
        yield "clean",address(text),goal,values.get(address(text),"")
        yield "heard",address(heard),observed,values.get(address(heard),"")
    for group,voice,_,text,goal,*_ in read("passage-asr")["rows"]:
        if group=="new" and voice=="irina":
            yield "extra",address(text),goal,""
    for case in SLOTS:
        yield "slots",*case


def receive(c,text,separate):
    ticket = c.voice.arm()
    result = Endpoint("скайнет" if separate else "скайнет "+text,time.monotonic(),1)
    p = c.voice.endpoint(ticket,result)
    check(c.voice.endpoint(ticket,result) is None,"ticket replay")
    if separate:
        check(p==dict(status="WAKE") and not c.host.pending,"wake")
        w = c.invoke("standby")
        p = c.voice.receive(w["id"],text,final=True)
        check(c.voice.receive(w["id"],text,final=True) is None,"duplicate follow-up")
    return p


def run(root,model,rules):
    name = "svm" if model else "rules"
    port = Windows(None,language.Understanding(model),{})
    effect = Mock(side_effect=AssertionError("execution"))
    port.execute = port.preview_focus = port.preview_close = effect
    port.plan = Mock(side_effect=lambda skill,value,op:Plan(skill,"fixture",value,lambda:True,effect,effect))
    rows = []
    with patch.object(profile,"LAB",root),closing(Host(name,True,platform=port,clock=lambda:NOW)) as host:
        host._perform = effect
        c = Console(host)
        for group,text,goal,value in cases(rules):
            results = []
            observed = ""
            for separate in (False,True):
                planned = port.plan.call_count
                p = receive(c,text,separate)
                check(not host.pending and planned==port.plan.call_count,"premature plan")
                if goal=="DENY":
                    check(p is None and not c.voice.preview and
                          port.language.read(text,NOW).skill=="DENY","false review "+text)
                    results.append("ignored")
                else:
                    check(p and p.get("text")==text and c.voice.inspect_review(p["review"])==(text,None),
                          "review "+text)
                    event = c.voice.preview[2]
                    intent = port.language.read(event.text,NOW)
                    observed = intent.value
                    check(event.text==text and not event.reply and intent.skill==goal and not intent.lookup
                          and value==observed,"argument "+text)
                    if group=="slots" and goal!="SET_TIMER":
                        # Only this simulated local decision can take a transcript to a proposal.
                        q = c.invoke("review",p["review"])
                        check(q["status"]=="ASK" and q["preview"]["skill"]==goal
                              and host.pending[3][:2]==(event,intent),"proposal "+text)
                        if goal=="CREATE_REMINDER":
                            when,body = value.split(" ",1)
                            target = q["preview"]["target"]
                            check([target["deadline"],target["body"]]==[int(when[1:]),body],"reminder")
                        else:
                            check(port.plan.call_count==planned+1 and
                                  port.plan.call_args.args[:2]==(goal,value),"plan")
                        c.invoke("cancel")
                        check(c.invoke("approve",q["nonce"])["status"]=="DENIED","revoked permit")
                        results.append("review/ASK")
                    else:
                        results.append("review")
                    c.invoke("cancel")
                    check(c.invoke("review",p["review"])["status"]=="DENIED","stale review")
                check(not host.pending and not c.voice.preview,"pending")
            rows.append([group,text,rules.get(text.lower()),goal,observed,*results])
        db = host.profile.db
        events = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        check(events==16 and port.plan.call_count==12 and not effect.called
              and not db.execute("SELECT 1 FROM external").fetchone(),"unexpected submit")
        return dict(rows=rows,events=events,plans=port.plan.call_count,calls=effect.call_count)


def main(stand,uid,assets):
    check(re.fullmatch("[a-f0-9]{12}",uid) and profile.LAB in stand.parents
          and profile.LAB in assets.parents,"lab")
    local(stand)
    local(assets)
    # Require the exact accepted product. The legacy table is data only.
    subprocess.run(["git","diff","--quiet",BASE,"--","src"],cwd=HERE.parent,check=True)
    root = stand/("r24-"+uid)
    root.mkdir()
    digest,rules = exact()
    legacy = subprocess.check_output(["git","show",RELEASE+":modules/intent_rules.py"],cwd=HERE.parent)
    corpus = json.loads((HERE/"intents.json").read_bytes())["intents"]
    examples = {s for item in corpus for s in item["examples"]}
    check(all(text.encode() in legacy for text,_,_ in SLOTS[:6]) and
          not any(text in examples for text,_,_ in SLOTS[6:]),"slot controls")
    classifier = Assets(assets,stand=root).get("nlu")
    plain = run(root,None,rules)
    ranked = run(root,Classifier(classifier.read_bytes()),rules)
    check(plain==ranked,"classifier changed route")
    data = dict(base=BASE,legacy=RELEASE,rules=digest,classifier=sha(classifier),
                inputs={n:sha(E/(n+".json")) for n in ("dictation","forms","passage-asr")},
                modes=["rules","svm"],**plain)
    out = root/"passage.json"
    with out.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print("R24",len(plain["rows"]),"rows x 2 paths x 2 modes, calls",plain["calls"],sha(out))
    print(out)


if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]))
