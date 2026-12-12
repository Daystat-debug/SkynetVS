"""Verify both primary streams and replay decisions before reading any answer key."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from collect_final import (OUT, BASE, PACKAGE, FILES, sources, old, require, load, valid, development,
                           material, verify_bridge, playback, dev)
from study import evaluate, pilot, splits, training, normalized
from benchmarks import score, METHODS


def identical(a,b,reason):
    require(old.encode(a)==old.encode(b),reason)


def verify(folder,sha):
    manifest = (folder/"seal.json").read_bytes()
    require(old.sha(manifest)==sha,"seal")
    pin = json.loads(manifest)
    require(pin["base"]==BASE and pin["desktop"]==PACKAGE and pin["selection"]=="rules"
            and pin["sources"]==sources() and set(pin["files"])==set(FILES),"sources")
    for f,v in pin["files"].items():
        require(old.sha((folder/f).read_bytes())==v,f)
    require(pin["files"]["run-1.json.gz"]==pin["files"]["run-2.json.gz"],"repeat")
    items = load(folder/"inputs.json")
    valid(items)
    w,study = development()
    identical(w,load(folder/"weights.json.gz"),"weights")
    identical(study,load(folder/"study.json.gz"),"small tests")
    data = load(folder/"run-1.json.gz")
    verify_bridge(data["bridge"])
    rebuilt,_ = playback(data["desktop"],items,w)
    identical(rebuilt,{k:v for k,v in data.items() if k not in ("desktop","bridge")},"replay")
    require(data["dev_exact"]=={"rules":15,"classifier":10} and data["simple"]=="rules","choice")
    for i in ("1","2"):
        timing = load(folder/("time-"+i+".json.gz"))
        require(len(timing["ns"])==len(dev())+len(material()[0])+len(items)
                and all(set(t)==set(METHODS) and all(0<=v<10**9 for v in t.values())
                        for t in timing["ns"]),"time")
    prior = score(*material(),data["controls"],data["desktop"],data["simple"])
    a = prior["stats"]["rules"]
    require(a["mandatory"] and a["direct_ok"]==212 and a["clarify_ok"]==50 and a["fault_ok"]==2
            and a["blocked_ok"]==291 and all(d["ok"] and d["exact"]
            for d in prior["details"]["rules"][:22]),"historical")
    require(not any(s["current_wrong"] for s in data["regression"]["classes"].values()),"shadow")
    return items,data,prior


def public(closed):
    texts = [t[-1] for t in training()]
    texts.extend(t[1] for rows in splits().values() for t in rows)
    texts.extend(t["obs"].text for name in ("probe","challenge") for t in pilot.tasks(name))
    from mechanism import CASES
    from guards import BRIDGE
    texts.extend(t[0] for t in (*CASES,*BRIDGE))
    texts.extend(x["text"] for x in load(OUT/"first/inputs.json"))
    if closed:
        texts.extend(x["text"] for x in load(OUT/"inputs.json"))
    return set(map(normalized,texts))


def assess(items,key,data,closed):
    counts = evaluate.validate(items,key,closed)
    known = public(closed)
    seen = set()
    for x,y in zip(items,key,strict=True):
        token = normalized(x["text"])
        require(token and token not in seen and token not in known,"duplicate or development overlap")
        seen.add(token)
        act,skill,value,other,hole = y["frame"]
        require(act in ("request","deny","dictation","quote","question","condition",
                        "compound","unsupported","conflict"),"act")
        require(hole in ("","unit","app","duration") and not x["fault"],"scope")
        if y["kind"]=="blocked":
            require(act!="request" or hole,"complete request blocked")
        if y["expected"]:
            action,target = y["expected"]
            from skynet_v2.semantics import NAMES
            require((action=="SET_TIMER" and type(target)==int and 0<target<=86400)
                    or (action in ("OPEN_APP","CLOSE_APP") and target in NAMES)
                    or (action=="CANCEL_TIMER" and target is None),"target")
    require(counts["clarify"] and counts["blocked"]>=200 and counts["direct"]>0
            and counts["direct"]+(counts["clarify"] if closed else 0)>=200,"minimum")
    actions = {y["frame"][1] for y in key if y["expected"]}
    require(actions.intersection({"SET_TIMER","CANCEL_TIMER"}) and
            actions.intersection({"OPEN_APP","CLOSE_APP"}),"domain coverage")
    result = score(items,key,data["rows"],data["desktop"],data["simple"])
    a = result["stats"]["rules"]
    pair = result["paired"]
    return dict(**result,closed=closed,counts=dict(counts),
                open_ready=not closed and a["mandatory"] and a["clarify_ok"]*100>=95*a["clarify"]
                           and not a["extra_question"],
                learned_thresholds=bool(closed and result["stats"]["learned"]["mandatory"]
                                        and pair["delta"]>=.05 and pair["lower"]>0))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("folder",type=Path)
    cli.add_argument("--seal",required=True)
    cli.add_argument("--key",type=Path)
    cli.add_argument("--key-hash")
    cli.add_argument("--report",type=Path)
    a = cli.parse_args()
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,"isolated")
    items,data,prior = verify(a.folder,a.seal)
    print("verified",len(items),a.seal)
    if a.key:
        raw = a.key.read_bytes()
        require(old.sha(raw)==a.key_hash,"key")
        demo = (OUT/"inputs.json").read_bytes()==(a.folder/"inputs.json").read_bytes()
        if demo:
            require(raw==(OUT/"key.json").read_bytes(),"demo key")
        result = assess(items,json.loads(raw),data,not demo)
        print("closed",result["closed"],"open_ready",result["open_ready"])
        print(result["stats"]["rules"],result["paired"])
        report = dict(seal=a.seal,key=a.key_hash,result=result,historical=prior)
        if a.report:
            from collect_final import LAB
            require(a.report.resolve().is_relative_to(LAB.resolve(strict=True)) and
                    not a.report.exists() and a.report.suffix==".gz","fresh D report")
            old.save(a.report,report)
        elif demo:
            identical(report,load(OUT/"report.json.gz"),"published scores")
    else:
        require(not a.key_hash and not a.report,"no key")


if __name__=="__main__":
    main()
