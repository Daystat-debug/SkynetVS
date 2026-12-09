"""Open development checks on disclosed 0.51/0.52 inputs. No future control inputs."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import probe as current

ROOT = HERE.parents[1]
DOC = ROOT / "docs/maintenance/core_52"
GATE = "В модуле gate как получить метку прохода"
COMPOSE = "Как получить выходную карточку в модуле compose"
NUM = "В модуле radixcheck какое условие для ступени канала и что вернёт ветвь"
PREF = "для проверки префикса"
JOIN = "для второй позиции склейки"

# Reference adjustments below belong solely to the open evaluator.
OPEN = [
 ("text_fronted","T02",f"Из первого текста {PREF}, каким образом получают метку прохода в модуле gate?"),
 ("text_revised","T09",f"{GATE} {PREF} из первого текста?"),
 ("join_order","T07",f"Из второго текста {JOIN}, {COMPOSE}?"),
 ("membership","T04","При сравнении с репликами как сформировать ключ отклика из первого текста в модуле reply?"),
 ("integer","A02",f"От 2 до 5, {NUM}?"),
 ("integer_redundant","A02",f"{NUM}, от 2 до 5 включительно, пожалуйста?"),
 ("qualified","T02",f"Именно при проверке префикса, {GATE} из первого текста {PREF}?"),
 ("owner_first","T01",f"{COMPOSE}: вход слева, место справа при склейке?"),
 ("owner_second","T01",f"{COMPOSE}: место слева при склейке, вход справа?"),
 ("unknown","T02",f"В модуле gate как получить «лунный ключ» из первого текста {PREF}?"),
 ("unknown_plain","T02",f"В модуле gate как получить лунный ключ из первого текста {PREF}?"),
 ("anaphora","T02",f"Даны первый и второй тексты. {GATE} из него {PREF}?"),
 ("opaque","T05",f"В модуле opaque как сформировать ключ панели из первого текста {PREF}?"),
 ("two_operations","T03","В модуле ambiguous как получить метку кадра из первого текста для первой позиции склейки?"),
 ("missing_source","T02",f"{GATE} {PREF}?"),
 ("missing_position","T01",f"{COMPOSE} из второго текста при склейке?"),
 ("missing_interval","A02",NUM+"?"),
 ("excluded_source","T02",f"{GATE} из первого текста {PREF}, не из второго текста?"),
 ("excluded_role","T01",f"{COMPOSE} из второго текста {JOIN}, не для первой позиции склейки?"),
 ("entry_boundary","T02",f"{GATE} из первого текста {PREF} за весь вызов?"),
 ("before","T01",f"{COMPOSE} из второго текста {JOIN} до склейки?"),
 ("after","T01",f"{COMPOSE} из второго текста {JOIN} после склейки?"),
 ("exclusive","A02",f"{NUM} от 2 до 5, исключая границы?"),
 ("residual","T02",f"{GATE} из первого текста {PREF}, только при повторном обращении?"),
]
REPLIES = {"missing_source":("source","из первого текста"),"missing_position":("role","вторую"),
           "missing_interval":("conditions","от 2 до 5")}
SPECIAL = {"unknown":"unknown_concept","unknown_plain":"unknown_concept","anaphora":"ambiguous","residual":"unparsed",
           **{k:"missing" for k in REPLIES}}
EXTRA = {
 "excluded_source":dict(owner="source",relation="positional",sign="negative",value=1),
 "excluded_role":dict(owner="consumer",relation="role",sign="negative",value="join.0"),
 "entry_boundary":dict(owner="result",relation="boundary",sign="positive",value="за весь вызов"),
 "before":dict(owner="transformation",relation="до",sign="positive",value="склейки"),
 "after":dict(owner="transformation",relation="после",sign="positive",value="склейки"),
 "exclusive":dict(owner="confirmed_quantity",relation="endpoints",sign="negative",value="included"),
}


def read(path):
    return json.loads(path.read_bytes())


def check(test, name):
    if not test:
        raise ValueError(name)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def reference_for(ident, task, rubric):
    """Evaluator only. Build the reference without running either question reader."""
    m = rubric[ident].get("meaning")
    if m is None:
        domain,term,role = {"T03":("ambiguous","метку кадра","join.0"),
                            "T05":("opaque","ключ панели","prefix.receiver")}[ident]
        event = task["events"][-1]["id"]
        entry, = [e["entry"] for e in task["events"] if e["step"]=="explain" and e["id"]==event]
        m = dict(domain=domain,term=term,use=role,event=event,explanation=entry["explanation"],
                 theory="text",origin_slot=0,
                 program={"T03":["lower","strip"],"T05":["upper","delete:?"]}[ident])
    slot = m["origin_slot"]
    numeric = m["theory"]=="integer"
    transformation = m["program"]
    conditions = []
    if numeric:
        data = rubric[ident]["additional"]
        transformation = dict(base=data["base"],position=data["position"],divisor=data["divisor"],
                              axiom="positional-v1: digit(b,k,n) = (abs(n) // b**k) % b; n integer")
        conditions = [dict(owner="confirmed_quantity",relation="closed_interval",
                           sign="positive",bounds=data["interval"])]
    ob = dict(theory=m["theory"],concept=m["event"],definition=m["explanation"],
              domain=m["domain"],domain_event=None,transformation=transformation,
              role=m["use"],conditions=conditions,boundary="reached_point",
              source=dict(binding="unrestricted" if slot is None else "positional",slot=slot,event=None),
              result="branch_consequence" if numeric else "expression")
    return dict(obligation=ob,wording=dict(area="модуле "+m["domain"],term=m["term"]))


def checks(stand):
    ext = stand/"external"
    os.environ["GIT_DIR"] = str(ext/"corpus.git")
    cases = {}
    rubric = read(DOC/"independent/Core52-independent-rubric.json")["tasks"]
    for label,ident,q in OPEN:
        task = dict(read(ext/f"input/tasks/{ident}.json"),question=q)
        reference_record = read(ext/f"results/run-1/{ident}.stdout")
        gold = reference_for(ident,task,rubric)
        ob = gold["obligation"]
        if label == "owner_first":
            ob["source"]["slot"] = 0
            gold["wording"]["source"] = "первого текста"
        if label == "owner_second":
            ob["role"] = "join.0"
        if label == "qualified":
            ob["conditions"].append(dict(owner="consumer",relation="context",sign="positive",value="prefix"))
            gold["wording"]["context"] = "проверке префикса"
        if label in EXTRA:
            ob["conditions"].append(EXTRA[label])
            if label == "entry_boundary":
                ob["boundary"] = EXTRA[label]["value"]
        # The supplied independent diagnostic is a value-level oracle, not parser evidence.
        reference = {k:gold[k] for k in ("obligation","wording")}
        baseline = current.execute(task,"baseline")
        trial = current.execute(task,inspect_alternatives=True)
        state = SPECIAL.get(label,"unsupported" if label in EXTRA else "unique")
        check(trial["reading"]["state"]==state,label+" reading")
        cases[label] = row = dict(task=task,baseline=baseline,independent=trial,expected_state=state)
        if label in REPLIES:
            field,answer = REPLIES[label]
            before, = trial["reading"]["candidates"]
            after = current.execute(task,reply=answer)
            resolved, = after["reading"]["candidates"]
            check(after["reading"]["clarification"]["before"]==before and
                  [k for k in ob if before["obligation"][k]!=resolved["obligation"][k]]==[field]
                  and resolved["obligation"]==ob and after["proof"]["state"]=="proved",label)
            row["followup"] = after
            invalid = current.execute(task,reply="и измените также смысл урока")
            check(invalid["reading"]["state"]=="missing" and invalid["proof"]["state"]=="not_attempted",label)
            row["invalid_reply"] = invalid
        if label=="anaphora":
            variants = trial["reading"]["candidates"]
            check([c["obligation"]["source"]["slot"] for c in variants]==[0,1] and
                  [r["state"] for r in trial["conditional_probes"]]==["proved","unproved"],label)
        if state in ("unknown_concept","unparsed","ambiguous"):
            check(trial["proof"]["state"]=="not_attempted",label)
            row["diagnostic_status"]="no_unique_reference"
            continue
        diagnostic = current.execute(task,"diagnostic",reference=reference)
        row["diagnostic"] = diagnostic
        # Expressibility is decidable before any control snapshot or manifest is supplied.
        preflight = current.execute({"events":task["events"],"question":q},"diagnostic",
                                    reference=reference,readback_only=True)
        expected_encoding = "inexpressible" if label in EXTRA else "expressible"
        check(preflight["proof"]["state"]==expected_encoding,label+" expressibility")
        row["reference_preflight"] = preflight["proof"]
        row["reference_stage"] = "after_clarification" if label in REPLIES else "original_question"
        attempted = row.get("followup",trial)
        predicted, = attempted["reading"]["candidates"]
        check(predicted["obligation"]==ob,label+" field agreement")
        check(set(predicted["grounds"])==set(ob) and all(predicted["grounds"].values()),label+" provenance")
        if label in EXTRA:
            check(diagnostic["proof"]["state"]=="inexpressible" and
                  trial["proof"]["state"]=="not_attempted",label+" representation")
        else:
            required = "unproved" if label in ("owner_first","opaque","two_operations") else "proved"
            check(attempted["proof"]["state"]==diagnostic["proof"]["state"]==required,label+" proof")
            if required == "unproved":
                reason = {"owner_first":"no_match_in_scope", "opaque":"unresolved_competitor",
                          "two_operations":"ambiguous"}[label]
                check(attempted["proof"]["reason"]==reason,label+" refusal")
            check(attempted["proof"]["certificate"]==diagnostic["proof"]["certificate"],label+" canonical record")
            if label=="owner_second":
                record = attempted["proof"]["certificate"]
                winner, = [r for r in record["application"]["candidates"] if r["state"]=="proved"]
                check(winner["slot"]==1 and winner["role"]=="join.0" and
                      winner["nodes"][winner["consumer"]]["ref"]["start"]==5,label+" f-string")
            elif required=="proved":
                for key in ("application","proof"):
                    check(attempted["proof"]["certificate"][key]==reference_record[key],label+" "+key)
                def facts(record):
                    view = record["public"]
                    fact = {k:v for k,v in view["application_fact"].items() if k != "certificate_sha256"}
                    return dict(view,application_fact=fact)
                check(facts(attempted["proof"]["certificate"])==facts(reference_record),label+" public boundary")
    # Replace only the carrier sentence; the expected obligation stays fixed.
    ordinary = cases["text_fronted"]
    corrupt = current.transfer(ordinary["task"],ordinary["diagnostic"]["reference"],
        ordinary["independent"]["proof"]["canonical"].replace("первого текста","второго текста"))
    check(corrupt["state"]=="transfer_loss" and corrupt["different_fields"]==["source"]
          and corrupt["certificate"] is None,"round trip mutation")
    qualified = cases["qualified"]
    stripped = current.transfer(qualified["task"],qualified["diagnostic"]["reference"],
                                ordinary["independent"]["proof"]["canonical"])
    check(stripped["state"]=="transfer_loss" and stripped["different_fields"]==["conditions"]
          and stripped["certificate"] is None,"dropped condition")
    return cases,dict(substitute_source=corrupt,drop_condition=stripped)


def scores(cases):
    states = Counter()
    representation = Counter()
    transfer = Counter()
    proof = Counter()
    outcomes = {}
    for label,row in cases.items():
        pred = row["independent"]
        states[(row["expected_state"],pred["reading"]["state"])] += 1
        actual = row.get("followup",pred)["proof"]
        ref = row.get("reference_preflight",{}).get("state")
        if ref:
            representation[ref] += 1
        if ref=="expressible":
            transfer["equal" if actual["recovered"]==row["diagnostic"]["reference"]["obligation"]
                     else "lost"] += 1
            proof[actual["state"]] += 1
        outcomes[label] = dict(baseline=row["baseline"]["certificate"]["state"],
            semantic=pred["reading"]["state"], independent=pred["proof"]["state"],
            clarified=row["followup"]["proof"]["state"] if "followup" in row else None,
            diagnostic=row.get("diagnostic",{}).get("proof",{}).get("state"))
    return dict(semantic=[dict(expected=a,observed=b,n=n) for (a,b),n in sorted(states.items())],
                reference_expressibility=representation,round_trip=transfer,
                proof_on_expressible=proof,outcomes=outcomes)


def regression(stand):
    old = json.loads(gzip.decompress((DOC/"arithmetic.json.gz").read_bytes()))["control"]
    rows = {}
    for folder in ("external","baseline"):
        path = stand/folder
        os.environ["GIT_DIR"] = str(path/"corpus.git")
        for task_path in sorted((path/"input/tasks").glob("*.json")):
            ident = task_path.stem
            task = read(task_path)
            expected = read(path/f"results/run-1/{ident}.stdout") if folder=="external" else old[ident]
            trial = current.execute(task)
            proof = trial["proof"].get("certificate")
            if proof is None:
                check(expected.get("reason") in ("no_unique_confirmed_sense","no_unique_confirmed_transformation")
                      and trial["reading"]["state"]=="unknown_concept",folder+ident)
            else:
                check(proof==expected,folder+ident+" full certificate")
            rows[folder+"/"+ident] = dict(task=task,independent=trial,identical_certificate=proof==expected)
    return rows


def isolation(stand):
    # The same sealed reading survives an unavailable object database. No proof on this path.
    task = read(stand/"external/input/tasks/T02.json")
    q = OPEN[0][2]
    first = current.semantic(q,task["events"],None)
    os.environ["GIT_DIR"] = str(stand/"absent.git")
    second = current.semantic(q,task["events"],None)
    check(first==second,"snapshot-independent reading")
    cmd = [sys.executable,"-I","-S","-B","-X","utf8",str(HERE/"semantic_process.py")]
    bad = subprocess.run(cmd,input=current.encode(dict(question=q,events=[],reply=None,manifest={})),
                         capture_output=True)
    check(bad.returncode and b"language-only protocol" in bad.stderr,"protocol leakage")
    test = """
import json, os, subprocess, sys
sys.path.insert(0,sys.argv[1])
from semantic_process import seal
assert 'chains' not in sys.modules and 'skynet_subject_snapshot' not in sys.modules
sys.addaudithook(seal)
blocked = {}
for name, action in [('file',lambda: open(sys.argv[2],'rb')),('directory',lambda: os.listdir('.')),
                     ('process',lambda: subprocess.run(['git','--version'],check=True))]:
    try:
        action()
    except PermissionError as exc:
        blocked[name] = str(exc)
print(json.dumps(blocked))
"""
    blocked = json.loads(subprocess.check_output([*cmd[:-1],"-c",test,str(HERE),str(stand/"regression.json")]))
    check(set(blocked)=={"file","directory","process"},"I/O seal")
    invalid = current.execute(dict(task,question=q,manifest={}))
    check(invalid["reading"]==first[0] and invalid["proof"]["state"]=="technical_error",
          "preserve pre-proof decision on invalid snapshot")
    return dict(first=first,second=second,rejected_extra_field=bad.returncode,blocked=blocked,
                invalid_snapshot=invalid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand",type=Path)
    p = parser.parse_args().stand.resolve()
    check(Path("D:/SkynetVS-Lab").resolve() in p.parents,"D: stand required")
    for key in ("TMP","TEMP","TMPDIR"):
        os.environ[key]=str(p/"tmp")
    cases,corrupt = checks(p)
    rows = regression(p)
    isolated = isolation(p)
    frozen_hashes = read(DOC/"independent/sha256.json")
    evidence = {k:sha((p/"external"/k).read_bytes()) for k in frozen_hashes
                if k.startswith("results/") and k!="results/processes.json"}
    check(len(evidence)==105 and all(v==frozen_hashes[k] for k,v in evidence.items()),"frozen streams")
    output = dict(cases=cases,altered_carrier=corrupt,regression=rows,isolation=isolated,
                  frozen_streams=evidence)
    data = current.encode(output)
    (p/"open53.json.gz").write_bytes(gzip.compress(data,mtime=0))
    (p/"scores53.json").write_bytes((json.dumps(scores(cases),indent=2,ensure_ascii=False)+"\n").encode())
    print(len(cases),"open cases;",len(rows),"legacy inputs;",len(evidence),"frozen outputs;",sha(data))


if __name__=="__main__":
    main()
