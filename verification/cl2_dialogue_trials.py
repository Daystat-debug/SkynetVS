"""Resume in a fresh worker on each turn. No future answers in the checkpoint."""
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cognitive_trials import HERE,batch,require,save

WORKER = "cl2_dialogue.py"


def main():
    data = json.loads((HERE/"cognitive_dialogues.json").read_bytes())["facts"]["home"]
    cases = json.loads((HERE/"cl2_dialogues.json").read_bytes())
    rows = []
    summary = dict(expected=0,answers=0,single=0,extra=0,turns=0,rejected=0)
    for i,x in enumerate(cases):
        values = list(data.items())+([("сушка",150)] if x.get("conflict") else [])
        facts = [dict(kind="duration",context="home",name=k,value=str(v),id=str(j))
                 for j,(k,v) in enumerate(values)]
        origin = dict(text=x["text"],episode=str(i),context="home",facts=facts,limit=x.get("limit",4))
        replies = x["replies"]
        baseline = dict(origin)
        if replies:
            baseline.update(reply=replies[0])
        b, = batch("cognitive_reason.py",[baseline])
        single = b.get("final",b["first"])
        current, = batch(WORKER,[dict(origin=origin)])
        rejected = []
        for a in replies:
            ticket = current["saved"]["current"]["question"]["ticket"]
            req = dict(current,reply=a,context="home",ticket=ticket)
            bad = deepcopy(req)
            if bad["saved"]["history"]:
                bad["saved"]["history"][0]["reply"] = "изменено"
            else:
                bad["saved"]["origin"]["facts"].clear()
            current,*errors = batch(WORKER,[req,bad,dict(req,context="work"),dict(req,ticket="foreign")])
            errors.extend(batch(WORKER,[dict(req,**current),dict(req,pin=current["pin"])]))
            require(errors==[{"error":"stale"}]*5)
            rejected.append(errors)
        replay, = batch(WORKER,[dict(origin=origin,continuous=replies)])
        require(replay==current)
        end = current["saved"]["current"]
        require(end["state"]==x["state"] and end["answer"]==x["answer"])
        hit = single["state"]=="answer" and single["answer"]==x["answer"]
        summary["single"] += hit
        summary["answers"] += end["state"]=="answer"
        summary["extra"] += end["state"]=="answer" and not hit
        summary["expected"] += 1
        summary["turns"] += len(replies)
        summary["rejected"] += 5*len(replies)
        rows.append(dict(**current,single=single,continuous=replay["pin"],rejected=rejected))
    save("v2-1",[WORKER,"cl2_dialogue_trials.py","cl2_session.py","cl2_dialogues.json",
         "cognitive_dialogues.json","cognitive_language.py","cognitive_core.py","cognitive_reason.py",
         "cognitive_trials.py","frames.py","../src/skynet/temporal.py","../src/skynet/knowledge.py"],
         dict(rows=rows,summary=summary))


if __name__=="__main__":
    main()
