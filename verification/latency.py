"""Warm local greeting measurements. No microphones, playback, approvals of effects or external calls."""
import json
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from simulator import ReplayHost
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.interface import Console
from skynet.language import Understanding
from skynet.host import Host
from skynet.native import Windows
from skynet.profile import check,LAB


def main():
    directory = Path(sys.argv[1]).resolve()
    check(LAB in directory.parents,"stand")
    uid = sys.argv[2]
    assets = Assets(directory/"assets")
    lang = Understanding(Classifier(assets.get("nlu").read_bytes()))
    phrase = "привет"
    hosts = []
    try:
        hosts.append(ReplayHost("latency-"+uid,True,clock=lambda:1000))
        for mode in ("text","voice"):
            hosts.append(Host("desk-"+mode+"-"+uid,True,platform=Windows(assets,lang,{})))
        old,typed,spoken = hosts
        text,voice = Console(typed),Console(spoken)
        def reviewed():
            key = voice.invoke("listen")["id"]
            proposal = voice.invoke("final",key,phrase)
            return voice.invoke("review",proposal["review"])
        routes = [lambda:old.submit(old.event(phrase)),lambda:text.invoke("text",phrase),reviewed]
        rows = []
        for i in range(120):
            row = [None]*3
            for j in range(3):
                k = (i+j)%3
                start = perf_counter_ns()
                reply = routes[k]()
                row[k] = perf_counter_ns()-start
                check(reply["status"]=="ANSWER" and not hosts[k].pending,"greeting")
            rows.append(row)
        for h in (typed,spoken):
            check(h.profile.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]==120 and not
                  h.profile.db.execute("SELECT 1 FROM external").fetchone(),"event count")
    finally:
        for host in hosts:
            host.close()
    report = dict(phrase=phrase,columns=["replay","text","reviewed_transcript"],ns=rows)
    out = directory/("latency-"+uid+".json")
    with out.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
    print(out)
    print("p95 ms",*[sorted(group)[113]/1e6 for group in zip(*rows)])


if __name__=="__main__":
    main()
