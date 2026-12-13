"""Compare the released exact commands to the current Desktop entry. No old imports."""
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
os.environ["QT_QPA_PLATFORM"]="offscreen"
from PySide6.QtWidgets import QApplication
from skynet.assets import Assets,sha
from skynet.classifier import Classifier
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.native import Windows
from skynet.profile import check,token,LAB
from skynet.voice import interruption

RELEASE = "069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba"
PATH = "modules/intent_rules.py"


def exact():
    source = subprocess.check_output(["git","show",RELEASE+":"+PATH],cwd=ROOT)
    node, = [n for n in ast.parse(source).body
             if isinstance(n,ast.AnnAssign) and getattr(n.target,"id",None)=="EXACT_INTENT_RULES"]
    commands = ast.literal_eval(node.value)
    check(len(commands)==len(node.value.keys)==86 and len(set(commands.values()))==15,"release table")
    return sha256(source).hexdigest(),commands


def readings(engine,text):
    intent = engine.read(text)
    suggestion = engine.suggestion(text) if intent.skill=="DENY" else None
    return [intent.skill,intent.value,suggestion,parse(suggestion).skill if suggestion else None]


def standby(assets,language):
    # The speech event is supplied as text. No microphone, output or timer loop.
    port = Windows(assets,language,DEFAULTS.copy())
    h = Host("desk-forms-"+token()[:16],True,platform=port)
    rows = []
    try:
        c = Console(h)
        view = Desktop(c,True)
        view.poller.stop()
        try:
            for word in ("остановись","стоп","хватит","замолчи","перестань слушать"):
                view.standby = True
                w = c.invoke("standby")
                phrase = "скайнет "+word
                draft = c.invoke("final",w["id"],phrase)
                q = c.invoke("review",draft["review"])
                check(view.standby and not view.worker,"premature")
                skill = q.get("preview",{}).get("skill")
                if skill:
                    check(skill=="STOP_LISTEN" and q["code"]=="windows","unexpected proposal")
                    outcome = c.invoke("approve",q["nonce"])
                    check(outcome["status"]=="SUCCEEDED" and not view.standby,"standby survived")
                    check(c.invoke("approve",q["nonce"])["status"]=="DENIED","duplicate")
                else:
                    check(q["status"]=="DENIED" and q["code"]=="no_playback","unexpected refusal")
                    outcome = q
                rows.append([word,q["status"],skill,outcome["code"],view.standby,interruption(phrase)])
                view.quiet()
        finally:
            view.exit()
        journal = [list(r) for r in h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        check(journal==[["STOP_LISTEN","SUCCEEDED"] for r in rows if r[2]],"standby journal")
        return dict(rows=rows,journal=journal)
    finally:
        h.close()


def run(stage):
    check(stage.resolve(strict=True)==stage and LAB in stage.parents,"stand")
    digest,commands = exact()
    app = QApplication([])
    assets = Assets(stage/"assets")
    engines = [Understanding(),Understanding(Classifier(assets.get("nlu").read_bytes()))]
    rows = []
    for text,expected in commands.items():
        clean = [readings(engine,text) for engine in engines]
        prefixes = ["не ","он сказал ","если нужно "]
        for prefix in prefixes:
            for engine in engines:
                check(readings(engine,prefix+text)==["DENY","",None,None],"indirect input "+prefix+text)
        rows.append([text,expected,*clean])
    data = dict(release=RELEASE,path=PATH,digest=digest,runner=sha(Path(__file__)),
                prefixes=prefixes,rows=rows,standby=[standby(assets,e) for e in engines])
    out = stage/("forms-"+token()[:12]+".json")
    with out.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print(out)


if __name__=="__main__":
    run(Path(sys.argv[1]))
