"""Targeted before/after controls for original obligations. Run against an explicit checkout."""
import argparse
import copy
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from open_checks import DOC, alternate, check, definitions, fixture, sha


def obligation_checks(checkout, processes):
    """Isolate the partial-order check using actual partial and completed CLI readings."""
    sys.path.insert(0,str(checkout/"tools/core_54"))
    from constructions import differences

    def obligation(label):
        output = json.loads(processes[label+"/C"]["stdout"])
        return output["reading"]["candidates"][0]["obligation"]

    cases = {}
    def compare(prior, field, proposed, lost):
        original = obligation(prior)
        candidate = dict(original, **{field:proposed})
        observed = differences(original, candidate)
        check(observed == lost, (prior,field,observed,lost))
        cases.setdefault(prior, []).append(dict(field=field, proposed=proposed, differences=observed))

    compare("keep-role","role",dict(binding="required",allowed=["join.1"]),[])
    compare("keep-role","role",dict(binding="required",allowed=["join.1","prefix.receiver"]),["role"])
    compare("keep-role","role",dict(binding="required",allowed=[]),["role"])
    compare("keep-second-gap","source",obligation("fill-source")["source"],[])
    compare("keep-second-gap","source",dict(slot=None,binding="unrestricted",event=None),["source"])
    compare("keep-interval","conditions",[],["conditions"])
    bounds = obligation("fill-interval")["conditions"]
    compare("keep-interval","conditions",bounds,[])
    compare("keep-interval","conditions",[dict(bounds[0],owner="consumer")],["conditions"])
    compare("keep-interval","conditions",[dict(bounds[0],sign="negative")],["conditions"])
    compare("keep-interval","boundary","whole_call",["boundary"])
    return cases


def run(root, checkout, before):
    root.mkdir(parents=True, exist_ok=False)
    tmp = root/"tmp"
    tmp.mkdir()
    for key in ("TMP", "TEMP", "TMPDIR", "LOCALAPPDATA", "PIP_CACHE_DIR"):
        os.environ[key] = str(tmp)
    git_dir = subprocess.check_output(["git","-C",str(checkout),"rev-parse","--absolute-git-dir"]).decode().strip()
    snapshot, _ = fixture(root)
    script = checkout/"tools/core_54/probe.py"
    lessons = json.loads((DOC/"open/lessons.json").read_bytes())
    subject = definitions("loom","нашивку","Последовательно: нижний регистр.","loom-new")
    numeric = definitions("scale","отметки","Восьмеричный разряд номер 2 абсолютного числа.","scale-new")
    processes, journals = {}, {}
    summary = {}

    def put(name, value):
        path = root/(name+".json")
        path.write_text(json.dumps(value,ensure_ascii=False),encoding="utf-8")
        return path

    def issue(key, args, **inputs):
        p = subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",str(script),*map(str,args)],
                           capture_output=True)
        processes[key] = dict(stdout=p.stdout.decode(),stderr=p.stderr.decode(),exit=p.returncode,**inputs)
        check(p.returncode == 0 and not p.stderr, (key,p.stderr.decode()))
        return json.loads(p.stdout)

    def confirmed(event):
        row = issue("lesson/"+event["id"],["proposal",put("event",event)],event=event)
        check(row.get("rule") is not None, event["id"])
        return [event,dict(step="confirm",id=event["id"],fingerprint=row["fingerprint"],replaces=None)]

    def question(label, text, journal, mode="C", *, events=subject, snap=snapshot, reply=None):
        task = dict(snap, question=text, events=events, knowledge=True)
        path = put("journal",journal)
        key = label+"/"+mode
        digest = sha(path.read_bytes())
        journals[digest] = journal
        args = ["run",put("task",task),"--journal",path,"--mode",mode]
        if reply is not None:
            args.extend(["--reply",reply])
        row = issue(key,args,task=task,journal=digest,reply=reply)
        summary[key] = [row["reading"]["state"],row["proof"]["state"],row["reading"].get("reason")]
        return row

    def blocked(row):
        check(row["reading"]["state"] != "unique" and row["proof"] == {"state":"not_attempted"},
              ("unexpected admission",row["reading"]["state"],row["proof"]["state"]))

    def conflict(row, original, fields):
        blocked(row)
        reading = row["reading"]
        check(reading["state"] == "ambiguous" and reading["reason"] == "original_relation_conflict",
              "expected a semantic conflict")
        check(any(c["existing"] == original and set(fields).issubset(c.get("fields", []))
                  for c in reading["acquisition"]["original_conflicts"]), (original, fields))

    def proved(row):
        check(row["proof"]["state"] == "proved", (row["reading"]["state"],row["proof"].get("reason")))
        return row["proof"]["recovered"]

    prefix = "Как получить нашивку в модуле loom "
    explicit = prefix+"из первого текста при склейке?"
    learned = prefix+"сырьё слева при склейке?"
    source = confirmed(lessons[0])
    wrong = alternate(lessons[2],"join-as-prefix","при склейке","для проверки префикса","для сравнения с репликами")
    pending = question("pending",explicit,source+[wrong])
    check(pending["reading"]["state"] == "missing" and
          pending["reading"]["candidates"][0]["obligation"]["role"]["allowed"] == ["join.0","join.1"],"pending")
    log = source + confirmed(wrong)
    for label, q, mode in [("explicit",explicit,"C"),("explicit",explicit,"B"),("learned",learned,"C")]:
        row = question(label,q,log,mode)
        if before:
            check(proved(row)["role"] == "prefix.receiver",label)
        else:
            conflict(row, "join_gap", ["role"])
            if label == "explicit":
                conflict(row, "partial_obligation", ["role"])
    both = prefix+"при склейке?"
    partial = question("two-gaps",both,log)
    continuation = question("two-gaps-reply",both,log,reply="из первого текста")
    if before:
        check(partial["reading"]["state"] == "missing" and
              partial["reading"]["candidates"][0]["obligation"]["role"] == "prefix.receiver","lost role")
        check(proved(continuation)["role"] == "prefix.receiver","answer to another gap")
    else:
        for result in (partial,continuation):
            conflict(result, "partial_obligation", ["role"])

    # The same frozen join constraint admits either explicitly taught position.
    position = copy.deepcopy(lessons[1])
    position["id"] = "within-join"
    for demo in [*position["examples"],position["counterexample"]]:
        lo,hi = demo["span"]
        demo["question"] = demo["question"][:lo]+"при склейке "+demo["question"][lo:]
        demo["span"] = [lo,hi+len("при склейке ")]
    position_log = confirmed(position)
    for i, side in enumerate(("слева","справа")):
        row = question("refine-"+side, prefix+"из первого текста при склейке ячейка "+side+"?",position_log)
        ob = proved(row)
        check(ob["source"]["slot"] == 0 and ob["role"] == f"join.{i}",side)
    residual = question("keep-second-gap",prefix+"при склейке ячейка справа?",position_log)
    blocked(residual)
    check(residual["reading"]["gap"] == "source","required source")
    row = question("fill-source",prefix+"при склейке ячейка справа?",position_log,reply="из первого текста")
    check(proved(row)["role"] == "join.1","source clarification")
    missing = question("keep-role",learned,source)
    blocked(missing)
    check(missing["reading"]["candidates"][0]["obligation"]["role"]["allowed"] == ["join.0","join.1"],"keep-role")
    row = question("reject-reply",learned,source,reply="для проверки префикса")
    blocked(row)
    check(proved(question("join-reply",learned,source,reply="вторую"))["role"] == "join.1","join-reply")

    consequence = alternate(lessons[4],"effect-echo","что вернёт ветвь","что вернёт ветвь","для проверки префикса")
    effect_log = confirmed(consequence)
    no_bounds = "В модуле scale проверка для отметки, что вернёт ветвь?"
    row = question("keep-interval",no_bounds,effect_log,events=numeric)
    blocked(row)
    check(row["reading"]["gap"] == "interval" and
          row["reading"]["candidates"][0]["obligation"]["conditions"][0]["bounds"] == "required","interval gap")
    row = question("fill-interval",no_bounds,effect_log,events=numeric,reply="от 2 до 5")
    check(proved(row)["conditions"][0]["bounds"] == [2,5],"grounded bounds")

    # Same surface name, opposite requested theory. Change only the construction reading.
    for target, term, events, src_word, dst_word in [
        ("text","нашивку",subject,"проверка для","получить"),
        ("integer","отметки",numeric,"получить","проверка для")]:
        demos = []
        for i, form in enumerate(("бирку","эмблему") if target == "text" else ("категории","меры")):
            head = src_word+" "+form
            area = "loom" if target == "text" else "scale"
            q = (f"Как {head} в модуле loom из первого текста для проверки префикса?" if target == "text"
                 else f"В модуле scale {head}, от 2 до 5 включительно, что вернёт ветвь?")
            start = q.index(head)
            demos.append(dict(question=q,span=[start,start+len(head)],explanation=dst_word+" "+form,
                              events=definitions(area,form,events[1]["entry"]["explanation"],f"demo-{i}")))
        event = dict(step="propose",id="as-"+target,scope="*",examples=demos,
                     counterexample=dict(demos[0],explanation="для сравнения с репликами"))
        teaching = confirmed(event)
        if target == "text":
            q = f"Как {src_word} {term} в модуле loom сырьё слева для проверки префикса?"
            teaching += source
        else:
            q = f"В модуле scale {src_word} {term}, между отметками 2 и 5, что вернёт ветвь?"
            teaching += confirmed(lessons[3])
        row = question("type-as-"+target,q,teaching,events=events)
        if before:
            check(proved(row)["theory"] == target,target)
        else:
            conflict(row, "integer" if target == "text" else "text", ["theory","result"])

    # Replay the archived task, its exact manifest and events, against the historical Git objects.
    history = json.loads(gzip.decompress((DOC.parent/"core_52/text.json.gz").read_bytes()))["historical"]
    archived = history["cases"]["C15"]
    os.environ["GIT_DIR"] = git_dir
    for mode in ("A","B","C","C0"):
        row = question("C15",archived["question"],[],mode,events=history["events"]+history["appended"],
                       snap={key:history[key] for key in ("commit","manifest")})
        if mode == "A":
            check(proved(row)["role"] == "join.0" and row["proof"]["certificate"] == archived["augmented"],"C15 A")
        else:
            blocked(row)
            check(row["reading"]["reason"] == "independent_join_position_required","C15 "+mode)
    evidence = dict(processes=processes,journals=journals,summary=summary)
    if not before:
        evidence["obligation_checks"] = obligation_checks(checkout, processes)
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand",type=Path)
    parser.add_argument("--implementation",type=Path,default=HERE.parents[1])
    parser.add_argument("--before",action="store_true")
    args = parser.parse_args()
    root = args.stand.resolve()
    check(Path("D:/SkynetVS-Lab").resolve() in root.parents,"D: stand required")
    evidence = run(root,args.implementation.resolve(),args.before)
    raw = json.dumps(evidence,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
    (root/"constraints.json.gz").write_bytes(gzip.compress(raw,mtime=0))
    print(len(evidence["processes"]),sha(raw))


if __name__ == "__main__":
    main()
