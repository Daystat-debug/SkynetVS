"""Reproducible open checks. Only the evaluator sees expected meanings and Git fixtures."""
import argparse
import copy
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import probe

DOC = HERE.parents[1]/"docs/maintenance/core_54"
CODE = """def straight(left, right):
    a = left.lower()
    b = right.lower()
    return f"{a} {b}"

def reverse(left, right):
    a = left.lower()
    b = right.lower()
    return f"{b} {a}"

def signal(left, right):
    a = left.lower()
    return a.startswith("x")

def compare(left, right):
    b = left.lower()
    return b in {"x", "y"}
"""
ARITH = """def select(packet):
    magnitude = abs(int(packet))
    far = magnitude // 4 // 16 % 8
    near = magnitude // 8 % 8
    if 2 <= near <= 5:
        return 702
    if far >= 2 and far <= 5:
        return 703
    return 0
"""


def check(value, label):
    if not value:
        raise AssertionError(label)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture(root):
    db = root/"sources.git"
    subprocess.run(["git", "init", "-q", "--bare", str(db)], check=True)
    os.environ.update(GIT_DIR=str(db), GIT_AUTHOR_NAME="Lab", GIT_COMMITTER_NAME="Lab",
                      GIT_AUTHOR_EMAIL="lab@example.invalid", GIT_COMMITTER_EMAIL="lab@example.invalid",
                      GIT_AUTHOR_DATE="2001-01-01T00:00:00Z", GIT_COMMITTER_DATE="2001-01-01T00:00:00Z")

    def git(args, data):
        return subprocess.check_output(["git", *args], input=data.encode()).decode().strip()

    def commit(text):
        manifest = {}
        entries = []
        for name, source in [("loom.py", text), ("scale.py", ARITH)]:
            oid = git(["hash-object", "-w", "--stdin"], source)
            manifest["modules/"+name] = oid
            entries.append(f"100644 blob {oid}\t{name}\n")
        tree = git(["mktree"], "".join(entries))
        root_tree = git(["mktree"], f"040000 tree {tree}\tmodules\n")
        return dict(commit=git(["commit-tree", root_tree], "Open Core 0.54\n"), manifest=manifest)
    return commit(CODE), commit(CODE.replace(".lower()", ".upper()"))


def definitions(domain, term, explanation, ident):
    return [dict(step="ask", id=ident), dict(step="explain", id=ident,
            entry=dict(head="entity", forms=[term], scope=[domain], explanation=explanation)),
            dict(step="confirm", id=ident, replaces=None)]


def suite(root):
    root.mkdir(parents=True, exist_ok=False)
    for key in ("TMP", "TEMP", "TMPDIR", "LOCALAPPDATA", "PIP_CACHE_DIR"):
        p = root/key.lower()
        p.mkdir()
        os.environ[key] = str(p)
    snapshot, second = fixture(root)
    proposals = probe.read(DOC/"open/lessons.json")
    text = definitions("loom", "нашивку", "Последовательно: нижний регистр.", "loom-new")
    integer = definitions("scale", "отметки", "Восьмеричный разряд номер 2 абсолютного числа.", "scale-new")
    stream, checks, interventions = {}, {}, {}
    journal = []

    def issue(args, key):
        p = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", *map(str,args)],
                           capture_output=True)
        stream[key] = dict(stdout=p.stdout.decode(), stderr=p.stderr.decode(), exit=p.returncode)
        check(p.returncode == 0 and not p.stderr, (key, p.stderr.decode()))
        return json.loads(p.stdout)

    def write(name, data):
        p = root/(name+".json")
        p.write_bytes(probe.core53.encode(data))
        return p

    def teach(event, events, replaces=None):
        path = write(event["id"], event)
        result = issue([HERE/"probe.py", "proposal", path], "proposal/"+event["id"])
        check("fingerprint" in result, result)
        return events+[event, dict(step="confirm", id=event["id"], fingerprint=result["fingerprint"],
                                    replaces=replaces)]

    for event in proposals:
        journal = teach(event, journal)
    write("journal", journal)

    def run(label, question, mode="C", events=None, lessons=None, source=None, reply=None):
        task = dict(snapshot if source is None else source, question=question,
                    events=text if events is None else events, knowledge=True)
        log = journal if lessons is None else lessons
        task_file = write("current-task", task)
        log_file = write("current-journal", log)
        key = label+"/"+mode
        args = [HERE/"probe.py", "run", task_file, "--mode", mode, "--journal", log_file]
        if reply is not None:
            args.extend(["--reply", reply])
        out = issue(args, key)
        stream[key].update(task=task, journal_sha256=sha(log_file.read_bytes()), reply=reply)
        reading, proof = out["reading"], out["proof"]
        checks[key] = [reading["state"], proof["state"], proof.get("reason")]
        return out

    def answered(row):
        check(row["proof"]["state"] == "proved", (row["reading"],row["proof"].get("reason")))
        candidate, = row["reading"]["candidates"]
        check(candidate["obligation"] == row["proof"]["recovered"], "transport")
        return candidate["obligation"]

    def stopped(row, state):
        check(row["reading"]["state"] == state and row["proof"]["state"] == "not_attempted",
              (state,row["reading"]["state"],row["proof"]["state"]))

    source_words = ["слева", "справа"]
    prefix = "Как получить нашивку в модуле loom "
    matrix = {}
    for i, side in enumerate(source_words):
        for j, position in enumerate(source_words):
            q = prefix+f"сырьё {side} ячейка {position}?"
            label = f"cross-{i}-{j}"
            for mode in ("A", "B", "C0"):
                stopped(run(label, q, mode), "unparsed")
            row = run(label, q)
            ob = answered(row)
            check(ob["source"]["slot"] == i and ob["role"] == f"join.{j}", label)
            cert = row["proof"]["certificate"]
            winner, = [c for c in cert["application"]["candidates"] if c["state"] == "proved"]
            check(winner["subject"][1] == ("straight" if i == j else "reverse")
                  and winner["slot"] == i and winner["role"] == f"join.{j}", label+" witness")
            matrix[i,j] = row
    q = prefix+"сырьё слева ячейка справа?"
    reference = matrix[0,1]
    different = run("other-code", q, source=second)
    check(reference["reading_sha256"] == different["reading_sha256"] and
          different["proof"]["state"] == "unproved", "snapshot independence")

    single = prefix+"сырьё справа для первой позиции склейки?"
    demo = proposals[0]["examples"][0]
    repeat = run("whole-exact", demo["question"], "B", events=demo["events"])
    check(repeat["reading"]["state"] == "unique" and repeat["reading"]["route"] == "whole_example"
          and repeat["reading"]["acquisition"]["matches"][0]["similarity"] == 1, "B exact example")
    for mode in ("B","C"):
        ob = answered(run("new-fillers", single, mode))
        check((ob["concept"], ob["source"]["slot"], ob["role"]) == ("loom-new",1,"join.0"), mode)
    tied = "В модуле loom как из первого текста получают нашивку перед склейкой?"
    for mode in ("B","C","C0"):
        stopped(run("implicit-position", tied, mode), "unsupported")
    one_side = copy.deepcopy(proposals[0])
    one_side["id"] = "unchanged-side"
    demo = one_side["examples"][1]
    demo["question"] = demo["question"].replace("справа", "слева")
    demo["span"][1] -= 1
    demo["explanation"] = "из первого текста"
    flat = teach(one_side, [])
    check(answered(run("one-demonstration-transfer",single,"B",lessons=flat))["source"]["slot"] == 1,
          "B has independent access to confirmed examples")
    stopped(run("one-demonstration-transfer",single,lessons=flat), "unparsed")
    newer = definitions("loom", "нашивку", "Последовательно: верхний регистр.", "loom-other")
    rebound = answered(run("whole-rebind-definition", single, "B", events=newer, source=second))
    check(rebound["concept"] == "loom-other" and rebound["transformation"] == ["upper"], "B rebind")
    arithmetic = "В модуле scale проверка для отметки, между отметками 2 и 5, какой итог у развилки?"
    numeric = run("arithmetic-composition", arithmetic, events=integer)
    ob = answered(numeric)
    check(ob["conditions"][0]["bounds"] == [2,5] and ob["result"] == "branch_consequence", "range")
    for mode in ("A","B","C0"):
        stopped(run("arithmetic-composition", arithmetic, mode, events=integer), "unparsed")
    inverted = run("reverse-bounds", arithmetic.replace("2 и 5", "5 и 2"), events=integer)
    stopped(inverted, "unsupported")
    for key, suffix, field in [("negation","не из второго текста","source"),
                                ("boundary","за весь вызов","result"),
                                ("order","после склейки","transformation")]:
        row = run(key, q[:-1]+", "+suffix+"?")
        stopped(row, "unsupported")
        conditions = row["reading"]["candidates"][0]["obligation"]["conditions"]
        check(any(c["owner"] == field and (key != "negation" or c["sign"] == "negative")
                  for c in conditions), key)
    row = run("residue", q[:-1]+", кроме соседней ветви?")
    stopped(row, "unparsed")
    check(row["reading"]["residual"], "missing residue")
    row = run("duplicate-owner", prefix+"сырьё справа из первого текста ячейка слева?")
    stopped(row, "unparsed")
    check(row["reading"]["reason"] == "multiple_relations_require_attachment", "duplicate source")
    row = run("reference-ambiguity", prefix+"из первого или второго текста ячейка справа?")
    stopped(row, "ambiguous")
    row = run("missing", prefix+"ячейка справа?")
    stopped(row, "missing")
    check(row["reading"]["gap"] == "source", "requested slot")
    check(answered(run("clarification", prefix+"ячейка справа?", reply="из первого текста"))
          ["source"]["slot"] == 0, "followup")

    orig = proposals[2]
    def alternate(ident, anchor, interpretation, counter):
        event = copy.deepcopy(orig)
        event["id"] = ident
        for demo in [*event["examples"],event["counterexample"]]:
            a,b = demo["span"]
            demo["question"] = demo["question"][:a]+anchor+demo["question"][b:]
            demo["span"] = [a,a+len(anchor)]
            demo["explanation"] = interpretation
        event["counterexample"]["explanation"] = counter
        return event
    before = prefix+"сырьё слева для сигнальной операции?"
    check(answered(run("before-revision", before))["role"] == "prefix.receiver", "v1")
    change = alternate("use2", "для сигнальной операции", "для сравнения с репликами", "для проверки префикса")
    revised = teach(change, journal, "use")
    write("revised", revised)
    check(answered(run("after-revision", before, lessons=revised))["role"] == "membership.needle", "v2")
    first = answered(reference)
    unchanged = run("unrelated-revision", q, lessons=revised)
    check(unchanged["reading"]["candidates"] == reference["reading"]["candidates"] and
          unchanged["proof"] == reference["proof"], "unrelated bindings")
    revoked = revised+[dict(step="revoke", id="place")]
    stopped(run("withdraw", q, lessons=revoked), "unparsed")
    check(answered(run("unrelated-withdraw", before, lessons=revoked))["role"] == "membership.needle", "local revoke")
    restored = dict(proposals[1], id="place-restored")
    restored_log = teach(restored, revoked)
    write("restored", restored_log)
    same = run("restore", q, lessons=restored_log)
    check(answered(same) == first and same["proof"] == reference["proof"], "replayed restored semantics")
    # Exercise the remaining typed explanation clauses with new teacher data.
    extra_log = journal
    for kind in ("value","quantity","scope"):
        demos = []
        for i, area in enumerate(("pilot","study")):
            term = ("пробы","метки")[i] if kind == "quantity" else ("пробу","метку")[i]
            definition = integer[1]["entry"]["explanation"] if kind == "quantity" else text[1]["entry"]["explanation"]
            ev = definitions(area,term,definition,area)
            if kind == "scope":
                anchor, explanation = f"секция модуле {area}", f"в модуле {area}"
                sentence = f"Как получить {term} {anchor} из первого текста для проверки префикса?"
            elif kind == "quantity":
                anchor, explanation = "порог величины "+term, "проверка для "+term
                sentence = f"В модуле {area} {anchor}, от 1 до 4 включительно, что вернёт ветвь?"
            else:
                anchor, explanation = "подготовить изделие "+term, "получить "+term
                sentence = f"Как {anchor} в модуле {area} из первого текста для проверки префикса?"
            start = sentence.index(anchor)
            demos.append(dict(question=sentence, span=[start,start+len(anchor)], events=ev,
                              explanation=explanation))
        alternative = {"scope":"в модуле other","value":"для проверки префикса",
                       "quantity":"что вернёт ветвь"}[kind]
        extra_log = teach(dict(id=kind,step="propose",scope="*",examples=demos,
                              counterexample=dict(demos[0],explanation=alternative)), extra_log)
    lexical = "Как подготовить изделие нашивку секция модуле loom сырьё слева ячейка справа?"
    check(answered(run("typed-terms-and-area",lexical,lessons=extra_log)) == first, "scope and concept")
    q_numeric = arithmetic.replace("проверка для", "порог величины")
    check(answered(run("typed-quantity",q_numeric,events=integer,lessons=extra_log))["theory"] == "integer",
          "numeric subject")
    protected = lexical.replace("нашивку","нашивку только при входе")
    stopped(run("bounded-filler",protected,lessons=extra_log), "unparsed")
    conflict = alternate("collision", "для проверки префикса", "для сравнения с репликами", "для проверки префикса")
    colliding = teach(conflict, journal)
    write("colliding", colliding)
    frozen_q = prefix+"из первого текста для проверки префикса?"
    collision = run("frozen-conflict", frozen_q, lessons=colliding)
    stopped(collision, "ambiguous")
    check(collision["reading"]["reason"] == "frozen_acquired_conflict" and
          {c["obligation"]["role"] for c in collision["reading"]["candidates"]}
          == {"membership.needle","prefix.receiver"}, "distinct frozen and acquired meanings")
    partial = run("owner-conflict", prefix+"сырьё слева для проверки префикса?", lessons=colliding)
    stopped(partial, "ambiguous")
    check(partial["reading"]["acquisition"]["coverage"]["complete"] and
          partial["reading"]["acquisition"]["original_conflicts"], "coverage independent of owners")
    stopped(run("pending", single, lessons=[proposals[0]]), "unparsed")
    pending_invalid = [proposals[0],dict(journal[1],fingerprint="0"*64)]
    stopped(run("stale-confirm", single, lessons=pending_invalid), "invalid_input")
    injected = dict(proposals[0], rule={"pattern":[]})
    stopped(run("teacher-template", single, lessons=[injected]), "invalid_input")

    # Mutations are a separate stream. Re-admit the intact and damaged records at 0.52's CLI.
    for theory, trial, events in [("text",reference,text), ("integer",numeric,integer)]:
        task = dict(snapshot, question=trial["proof"]["canonical"], events=events, knowledge=True)
        for damage in ("intact","cut-consumer","wrong-public-ref"):
            record = copy.deepcopy(trial["proof"]["certificate"])
            winner, = [c for c in record["application"]["candidates"] if c["state"] == "proved"]
            if damage == "cut-consumer":
                winner["edges"] = [e for e in winner["edges"] if not e[1].startswith(winner["role"]+"[")]
            elif damage == "wrong-public-ref":
                record["public"]["application_fact"]["refs"][0]["excerpt_sha256"] = "0"*64
            label = theory+"/"+damage
            result = issue([HERE.parent/"core_52/probe.py",write("verify-task",task),
                            "--verify-record",write("verify-record",record)], "intervention/"+label)
            interventions[label] = result
            check(result["state"] == ("answered" if damage == "intact" else "rejected"), label)
            expected = {"cut-consumer":"unbound_consumer", "wrong-public-ref":"public_view_mismatch"}
            check(result.get("reason") == expected.get(damage), label+" reason")
            stream["intervention/"+label].update(task=task,record=record)
    journals = [[],journal,revised,revoked,restored_log,extra_log,flat,colliding,[proposals[0]],pending_invalid,[injected]]
    return dict(processes=stream, journals={sha(probe.core53.encode(j)):j for j in journals},
                questions=checks, interventions=interventions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    args = parser.parse_args()
    root = args.stand.resolve()
    check(Path("D:/SkynetVS-Lab").resolve() in root.parents, "stand on D:")
    one = suite(root/"run-1")
    two = suite(root/"run-2")
    check(one == two, "independent repetitions differ")
    data = probe.core53.encode(one)
    (root/"traces.json.gz").write_bytes(gzip.compress(data, mtime=0))
    summary = dict(questions=one["questions"], processes_per_repeat=len(one["processes"]),
                   identical_repeats=True, trace_sha256=sha(data),
                   proof_interventions={k:v["state"] for k,v in one["interventions"].items()})
    (root/"scores.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
    print(summary["processes_per_repeat"], sha(data))


if __name__ == "__main__":
    main()
