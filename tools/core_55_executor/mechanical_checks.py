"""Audit the reduced PUBLIC run. Never invoke this fixture-specific verifier on independent inputs."""
import argparse
import collections
import copy
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from inputs import encode, load_json, sha, validate, verify_objects
from teacher import respond, validate as validate_bank
from metrics import attributable
from wire import require


def rejected(function):
    try:
        function()
    except ValueError as exc:
        return str(exc)
    raise AssertionError("invalid input accepted")


def check_inputs(plan, bank):
    controls = {"strict_size":rejected(lambda:validate(plan,bank))}
    for key in ("rubric","reference","expected"):
        data = copy.deepcopy(plan)
        data["series"][0]["lessons"][0][key] = {}
        controls[key] = rejected(lambda:validate(data,bank,True))
    data = copy.deepcopy(bank)
    data["lessons"][0]["policy"] = "fixed"
    controls["teacher_policy_route"] = rejected(lambda:validate(plan,data,True))
    data = copy.deepcopy(plan)
    data["series"][0]["transfers"]["usage"][0] = data["series"][0]["lessons"][0]
    controls["original_as_transfer"] = rejected(lambda:validate(data,bank,True))
    # Dimension test only. These public placeholder strings are never sent to Core or written as a corpus.
    full = dict(format=plan["format"],series=[])
    for i in range(4):
        suite = copy.deepcopy(plan["series"][i//2])
        for family,size in (("familiar",6),("special",4),("usage",2),("concept",2),("composition",4)):
            group = suite if family in ("familiar","special") else suite["transfers"]
            group[family] = [dict(suite["lessons"][0],question=f"Public shape check {i}-{family}-{n}?")
                             for n in range(size)]
        full["series"].append(suite)
    validate(full,bank)
    full["series"][0]["special"].pop()
    controls["missing_special"] = rejected(lambda:validate(full,bank))
    return controls


def audit(root,repeat,bank):
    audit = collections.Counter()
    results, last, histories = {},{},{}
    index = load_json(root/f"index-{repeat}.json")
    with gzip.open(root/f"run-{repeat}.jsonl.gz","rb") as source:
        for i,line in enumerate(source,1):
            record = json.loads(line)
            sig = index[i-1]
            for k in ("stdin","stdout","stderr"):
                require(sha(record[k].encode())==sig[k],"raw stream digest")
            require(record["exit"]==0 and record["stderr"]=="","process failure")
            p,label,op = (record[k] for k in ("profile","label","op"))
            inp,out = (json.loads(record[k]) for k in ("stdin","stdout"))
            if label.endswith("/own"):
                require(op=="prove" and inp["reply"] is None,"teacher help on transfer")
                audit["own_transfers"]+=1
            if op!="teacher":
                w = record["worker"]
                require(set(w)=={"stdin","stdout","stderr","process.json"} and
                        all(sha(w[k].encode())==sig["worker"][k] for k in ("stdin","stdout","stderr")),"worker bytes")
                wire = json.loads(w["stdin"])
                require(not set(wire)&{"task","commit","manifest","bank","rubric","reference","expected","proof"},
                        "inadmissible worker context")
                audit["worker"]+=1
            if op=="start":
                histories[p]=[]
            if op in ("start","reply"):
                last[p]=out["state"]["request"]
            elif op=="teacher":
                require(inp==dict(request=last[p],history=histories[p]) and
                        all(k in ("SystemRoot","WINDIR") for k in record["env"]), "excess teacher context")
                require(respond(bank,**inp)==out,"teacher not reproducible from its view")
                histories[p].append(dict(request=inp["request"],answer=out))
                audit["teacher"]+=1
            elif op in ("prove","compare-prove"):
                require(out["receipt"]==sha(encode(dict(input=wire,reading=out["reading"]))),"receipt")
                results[p,label]=(inp,out)
                audit["receipts"]+=1
    require(i==len(index) and audit["own_transfers"]==16,"audit count")
    for policy in ("target","fixed","first","schedule"):
        for sid in (1,2):
            p=f"s{sid}-{policy}"
            name="composition-1"
            normal,base=results[p,name+"/same-C"]
            require(results[p,name+"/own"][1]==base,"own/common mismatch")
            require(results[p,name+"/same-B"][0]["journal"]==normal["journal"],"B/C journal mismatch")
            require(results[p,name+"/empty"][0]["journal"]==[], "empty baseline")
            require(results[p,name+"/provided"][1]["proof"]["state"]=="proved","provided comparator")
            for label in (("lesson-1","lesson-2") if sid==1 else ("lesson-1",)):
                selected = name if sid==1 else "concept-1"
                on,full = results[p,selected+"/same-C"]
                off,disabled = results[p,selected+"/disable-"+label]
                version = off["journal"][-1]["id"]
                require(attributable(version,on,full,off,disabled,full["proof"]["state"]=="proved",
                                     disabled["proof"]["state"]=="proved"),"public causal witness")
                fork=p+"-manage-"+label
                require(results[fork,selected+"/revoked"][1]["proof"]==disabled["proof"]
                        and results[fork,selected+"/restored"][1]["proof"]==full["proof"],"live revoke/restore")
                audit["attributed_and_restored"]+=1
            if sid==2:
                require(results[p,"lesson-2/original-after"][1]["proof"]["state"]!="proved"
                        and base["proof"]["state"]!="proved","unavailable lesson denominator")
                audit["failed_lesson_with_transfer"]+=1
        require(results[f"s1-{policy}-special-1","special-1/original-after"][0]["reply"]=="из второго текста",
                "lost one-time clarification")
    return dict(audit)


def review_controls(root,bank):
    with gzip.open(root/"run-1.jsonl.gz","rb") as f:
        msg = next(json.loads(r["stdin"]) for line in f if (r:=json.loads(line))["op"]=="teacher"
                   and json.loads(r["stdin"])["request"]["kind"]=="confirm")
    changed = copy.deepcopy(bank)
    changed["lessons"][0]["confirmation_scope"] = "loom"
    require(respond(changed,**msg)["action"]=="amend","scope amendment")
    changed["lessons"][0]["accept"] = None
    require(respond(changed,**msg)["action"]=="decline","teacher veto")
    ambiguous = copy.deepcopy(bank)
    numeric = next(row for row in ambiguous["lessons"] if row["accept"]["name"]=="interval")
    numeric["glosses"]["между отметками 2 и 5"] = "от 2 до 5 включительно"
    validate_bank(ambiguous)
    req = dict(kind="explain",quote="между отметками 2 и 5",ticket="public-test")
    require(respond(ambiguous,req,[])["action"]=="decline","ambiguous quote")
    # Unseen contradictory witness for a different proposed local interpretation.
    changed = copy.deepcopy(bank)
    demo = copy.deepcopy(changed["lessons"][0]["positive"][0])
    demo["question"] += " "
    changed["lessons"][0]["positive"].append(demo)
    wrong = copy.deepcopy(msg)
    wrong["request"]["proposal"]["rule"]["name"] = "join"
    require(respond(changed,**wrong)["action"]=="positive","supplemental disconfirming witness")
    return ["scope amendment","teacher veto","ambiguous matching decline","supplemental witness"]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public_run",type=Path)
    args=parser.parse_args()
    root=args.public_run
    require(load_json(root/"complete.json")["public_smoke"],"public run only")
    plan,bank=(load_json(root/(key+".json")) for key in ("plan","bank"))
    controls=check_inputs(plan,bank)
    import os
    input_meta=load_json(root/"inputs.json")
    source=input_meta["sources"][0]
    controls["wrong_git_blob"]=rejected(lambda:verify_objects({(source["commit"],source["path"]):"0"*40},
                                               Path(input_meta["objects"]),os.environ))
    counts=[audit(root,n,bank) for n in (1,2)]
    require(counts[0]==counts[1],"unequal mechanical totals")
    print(json.dumps(dict(per_repeat=counts[0],rejections=controls,teacher_controls=review_controls(root,bank)),
                     ensure_ascii=False,indent=2))
