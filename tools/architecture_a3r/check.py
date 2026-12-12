"""Offline replay of learning and independent checks of proposals, raw SQL and outcomes."""
import argparse
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from evidence import BASE,OUT,PATHS,language,sha,encode,require,sources


def inspect_language(data):
    for series,n in (("probe",22),("challenge",44)):
        rows = data[series]["rows"]
        require(len(rows)==n,series)
        for row in rows:
            task = row["task"]
            def claim_set(key):
                return sorted(encode(o["claim"]) for o in row[key]["options"])
            require(claim_set("union-rules")==claim_set("union-learned"),"different pools")
            for name in PATHS:
                p = row[name]
                choices = [o["claim"]["frame"] for o in p["options"]]
                score = p["score"]
                require(1<=len(choices)<=8 and score["top"]==(choices[0]==task["gold"]) and
                        score["top3"]==(task["gold"] in choices[:3]) and
                        score["available"]==(task["gold"] in choices),"rank")
                asked = p["decision"]["status"]=="ask"
                require(asked==(p["answer"] is not None),"answer access")
                if asked:
                    require(not p["decision"]["effect"],"premature effect")
                actual = (p["answer"] or p["decision"])["effect"]
                require(not actual or actual==task["effect"],"wrong effect")
                q = p["decision"]["reason"] if asked else ""
                ok = actual==task["effect"] and (task["kind"]=="blocked" or q==task["gold"]["hole"])
                require(score["success"]==ok and score["asked"]==q,"score")
    require(len(data["controls"])==24 and all(v["status"]=="deny" for v in data["controls"].values()),
            "policy injection")
    causal = data["interventions"]
    require(causal["rule_heads_absent"]==causal["learned_heads_absent"]==66,"isolation")
    replies = causal["same_question"]["continuations"]
    require(replies["эдж"]["effect"]==["OPEN_APP","edge"] and replies["хром"]["effect"]==["OPEN_APP","chrome"]
            and not replies["не надо"]["effect"],"dialog")
    proof = data["mechanism"]
    require(len(proof["rows"])==12 and len(proof["mutations"])==5,"proof coverage")
    for row,v in zip(proof["rows"],[252,252,252,724,3780]+[None]*7,strict=True):
        require(row["decision"]["effect"]==(["SET_TIMER",v] if v else []),"arithmetic")
    require(all(x["decision"]["status"]=="deny" for x in proof["mutations"]),"mutation")


def inspect_device(rows):
    require(len(rows)==5 and rows[0]["before"]==rows[0]["after"] and
            not rows[0]["first"]["decision"]["effect"] and "turn" not in rows[0],"veto")
    for i,status in enumerate(("SUCCEEDED","SUCCEEDED","UNKNOWN","DENIED"),1):
        row = rows[i]
        t,b = row["turn"],row["duplicate"]
        state = row["after"]
        require(row["before"]==rows[i-1]["after"] and t["snapshot"]==b["snapshot"]==state,"state chain")
        require(len(state["calls"])==min(i,3) and len(state["effects"])==min(i,2) and
                len(state["ops"])==i and len({c["op"] for c in state["calls"]})==min(i,3),"counts")
        require(t["reply"]["status"]==status and b["reply"]==dict(t["reply"],replayed=True)
                and not any(isinstance(v,dict) and "tts" in v for v in b["events"]),"replay")
        timer, = state["timer"]
        require(timer["deadline"]==1540 and timer["state"]==("active" if i==1 else "cancelled")
                and timer["gen"]==min(i,2),"observed timer")
        if i<=2:
            op = t["reply"]["operation"]
            require(timer["op"]==op==state["calls"][-1]["op"]==state["effects"][-1]["op"]
                    and timer["id"]==state["effects"][-1]["target"]==t["reply"]["target"]
                    and t["events"].index("observed") < t["events"].index("committed")
                    < t["events"].index("before_speech"),"success evidence")
        else:
            require(state["timer"]==rows[2]["after"]["timer"] and state["ops"][2]["phase"]=="unknown"
                    and "applied" not in t["events"],"unverified")
    require(rows[4]["turn"]["reply"]["code"]=="reconcile_first","unsafe recovery")


def mutations(data):
    tests = []
    for label in ("truth","rank","early","extra","false_success","repeat","timer","injection"):
        d = deepcopy(data)
        row = d["probe"]["rows"][0]["rules"]
        last = d["bridge"][4]
        if label=="truth":
            row["decision"]["effect"]=["OPEN_APP","wrong"]
        if label=="rank":
            row["score"]["top"]=False
        if label=="early":
            row["answer"]={"effect":[]}
        if label=="extra":
            last["after"]["calls"].append({})
        if label=="false_success":
            d["bridge"][3]["turn"]["reply"]["status"]="SUCCEEDED"
        if label=="repeat":
            last["duplicate"]["reply"]["replayed"]=False
        if label=="timer":
            d["bridge"][1]["after"]["timer"][0]["deadline"]+=1
        if label=="injection":
            d["mechanism"]["mutations"][0]["decision"]["status"]="propose"
        try:
            inspect_language(d)
            inspect_device(d["bridge"])
        except ValueError as ex:
            tests.append((label,str(ex)))
        else:
            raise AssertionError(label)
    return tests


def check(folder):
    summary = json.loads((folder/"summary.json").read_bytes())
    require(summary["base"]==BASE and summary["sources"]==sources(),"source")
    require(set(summary["files"])=={f"{part}-{i}.json.gz" for part in ("run","time") for i in (1,2)},"files")
    for f,h in summary["files"].items():
        require(sha((folder/f).read_bytes())==h,f)
    for i in (1,2):
        stream = gzip.decompress((folder/f"run-{i}.json.gz").read_bytes())
        require(sha(stream)==summary["trace"],"trace")
        times = json.loads(gzip.decompress((folder/f"time-{i}.json.gz").read_bytes()))
        for k,n in (("probe",22),("challenge",44)):
            require(len(times[k])==n and all(set(t)==set(PATHS) and all(0<=v<10**9 for v in t.values())
                                             for t in times[k]),"time")
    data = json.loads(stream)
    inspect_language(data)
    inspect_device(data["bridge"])
    rebuilt,_ = language()
    require(encode(rebuilt)==encode({k:v for k,v in data.items() if k!="bridge"}),"replay")
    require(summary["stats"]=={k:data[k]["stats"] for k in ("probe","challenge")},"summary")
    print(summary["trace"],mutations(data))


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--folder",type=Path,default=OUT)
    check(p.parse_args().folder)
