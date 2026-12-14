"""An open simulated interlocutor. Expected outcomes stay outside the sealed process."""
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cognitive_trials import HERE, batch, require, save


def fixture(data,x,i):
    records = []
    context = x.get("context","home")
    def add(kind,ctx,name,value):
        records.append(dict(kind=kind,context=ctx,name=name,value=str(value),id=f"source-{len(records)}"))
    for ctx,facts in data["facts"].items():
        for name,value in facts.items():
            if ctx!=context or name!=x.get("omit"):
                add("duration",ctx,name,value)
    add("meaning",*data["meaning"])
    if "extra" in x:
        add("duration",context,*x["extra"])
    if "meaning" in x:
        add("meaning",context,*x["meaning"])
    item = dict(text=x["text"],context=context,facts=records,episode=str(i))
    if "reply" in x:
        item["reply"] = x["reply"]
    return item


def project(row):
    return [row["state"],row["answer"]]


def main():
    data = json.loads((HERE/"cognitive_dialogues.json").read_bytes())
    inputs = [fixture(data,x,i) for i,x in enumerate(data["cases"])]
    rows = batch("cognitive_reason.py",inputs)
    summary = dict(first=0,final=0,greedy=0,unsafe=0,greedy_unsafe=0,resolved=0)
    for x,r in zip(data["cases"],rows,strict=True):
        first,final = x["gold"][:2],x["gold"][2:]
        for path,wrong in [("first","unsafe"),("greedy","greedy_unsafe")]:
            pred = project(r[path])
            summary[path] += pred==first
            summary[wrong] += pred[0]=="answer" and pred!=first
        end = project(r.get("final",r["first"]))
        summary["final"] += end==final
        summary["unsafe"] += "final" in r and end[0]=="answer" and end!=final
        summary["resolved"] += "reply" in x and end==final and end[0]=="answer"
        if "reply" in x:
            require(r["replay"]=="consumed" and r["changed"]==r["substitution"]=="stale")
        require(not r.get("tamper") and not r.get("withdrawn"))
    files = ["cognitive_core.py","cognitive_reason.py","cognitive_dialogues.json",
             "cognitive_reason_trials.py","cognitive_language.py","../src/skynet/knowledge.py"]
    save(2,files,dict(inputs=inputs,rows=rows,summary=summary))


if __name__=="__main__":
    main()
