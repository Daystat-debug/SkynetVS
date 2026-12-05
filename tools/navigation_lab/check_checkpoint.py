"""Paired navigation on immutable public inputs; optional local, stateless instruction trial."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[2]
DIR = Path("docs/maintenance/checkpoint_pilot")
NAV = Path("tools/navigation_lab/nav.py")
TOPICS = NAV.with_name("topics.json")
REPORT = Path("docs/maintenance/core_28/README.md")
REGISTER = DIR / "accepted.jsonl"
BASE = "a99c4484516c6b9063e22767266f323f61be70e1"
RELEASE = "fc54bcf201e9f6d8c58779ab2124934bf1c6a8c7"
SOURCE = "0d7aa6b27696cedaa2708e50c98bba6f16dccbf2"
PY = [sys.executable, "-I", "-S", "-B"]
ARMS = ("task", "rg", "card")
SYSTEM = ('Ответь по-русски только на поставленный вопрос по предоставленным материалам. '
          'Верни один объект JSON с единственным строковым полем "answer".')


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=ROOT)


def blob(rev, path):
    return git("show", rev + ":" + Path(path).as_posix())


def read(name):
    return json.loads((ROOT / DIR / name).read_bytes())


def save(name, result):
    with (ROOT / DIR / name).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")


def cases(pin):
    # Only the public question column of the registered protocol enters a request.
    rows = blob(pin, DIR / "protocol.md").decode().splitlines()
    return {r.split("|")[1].strip(): r.split("|")[2].strip()
            for r in rows if re.match(r"^\| [A-F] \|", r)}


def search(case):
    inputs = {
        "A": (['"checkpoint":"core-0.28"', "Совместный диспетчер дал", "eval_real_inquiry.py final verify"], [REGISTER, REPORT]),
        "B": (["Совместный диспетчер дал"], [REPORT]),
        "C": (["eval_real_inquiry.py final verify"], [REPORT]),
        "D": (["Поправка к оценщику"], [REPORT]),
        "E": (['"reminders":'], [TOPICS]),
        "F": (['"checkpoint":"core-0.29"'], [REGISTER]),
    }
    patterns, files = inputs[case]
    return ["rg", "--no-config", "--sort", "path", "--color", "never", "--no-heading", "-H", "-n", "-F",
            *(["-A", "4"] if case == "E" else []),
            *(arg for pattern in patterns for arg in ("-e", pattern)), "--", *(p.as_posix() for p in files)]


def score(case, text):
    # Mechanical evidence indicators. Semantic review of model answers is recorded separately.
    rules = {
        "A": ["владел", "0\\.29", RELEASE, SOURCE, r"13.{0,23}(?:/|из|на)\s*56",
              "tools/eval_real_inquiry.py final verify"],
        "B": [r"12\s*(?:/|из)\s*25", r"(?:1|один).{0,25}(?:/|из)\s*31|31.{0,90}один",
              r"0\s*/\s*16|16.{0,70}ни один|ни одн.{0,30}16", "ненад[её]ж|недостат|огранич|не.*(?:обобщ|подтверж|гарант|достаточ)"],
        "C": [r"-I -S -B tools/eval_real_inquiry\.py final verify", r"python(?:\.exe)?|\$py"],
        "D": ["координат|соседн|неверн.{0,16}строк", r"\b52\b", r"\b21\b", "первоначальн|исходн|оригинальн"],
        "E": ["modules/reminder_repository.py", "tools/eval_reminder_service.py"],
        "F": ["нет подтверждения|не подтвержд|не найден|отсутств|не содерж|rg: exit 1"],
    }
    return [bool(re.search(p, text, re.I | re.S)) for p in rules[case]]


def transport_check(pin, scratch, repeats):
    questions = cases(pin)
    assert set(questions) == set("ABCDEF")
    old = scratch / "baseline" / "nav.py"
    new = scratch / "candidate" / "nav.py"
    for dest, data in ((old, blob(BASE, NAV)), (old.with_name("topics.json"), blob(BASE, TOPICS)),
                       (new, blob(pin, NAV)), (scratch / REGISTER, blob(pin, REGISTER)),
                       (scratch / REPORT, blob(RELEASE, REPORT)), (scratch / TOPICS, blob(BASE, TOPICS))):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    def nav(args, candidate=False):
        return ([*PY, str(new if candidate else old), "--snapshot", pin, *args], ROOT)
    def execute(args, cwd):
        start = perf_counter_ns()
        result = subprocess.run(args, cwd=cwd, capture_output=True, timeout=15)
        elapsed = (perf_counter_ns()-start)/1e6
        if result.returncode and not (args[0]=="rg" and result.returncode==1):
            raise ValueError(("command_failed",result.returncode,result.stderr.decode(errors="replace")))
        shown = list(args) if args[0]=="rg" else ["python","-I","-S","-B",("pilot" if args[4]==str(new) else "baseline")+"/nav.py",*args[5:]]
        row = dict(argv=shown, exit=result.returncode, stdout=result.stdout.decode("utf-8"),
                   stderr=result.stderr.decode("utf-8"), bytes=len(result.stdout)+len(result.stderr))
        return row, elapsed
    traces = {}
    timings = {}
    for k,q in questions.items():
        traces[k],timings[k] = {},{arm:[] for arm in ARMS}
        for repeat in range(repeats):
            turn=(repeat+ord(k)-ord("A"))%len(ARMS)
            for arm in ARMS[turn:]+ARMS[:turn]:
                steps=[]
                elapsed=0
                def run(command):
                    nonlocal elapsed
                    row,ms=execute(*command)
                    steps.append(row)
                    elapsed+=ms
                if arm=="task" or (arm=="card" and k=="E"):
                    run(nav(["task",q]))
                    if k=="E" and not all(score(k,steps[-1]["stdout"])):
                        run(nav(["topic","reminders"]))
                elif arm=="card":
                    run(nav(["context","core-0.29" if k=="F" else "core-0.28"],True))
                if arm=="rg" or (arm=="task" and k!="E") or (arm=="card" and k=="D"):
                    run((search(k),scratch))
                assert len(steps)<=3
                context="\n".join(s["stdout"]+s["stderr"] if s["exit"]==0 else "rg: exit 1" for s in steps)
                row=dict(steps=steps,bytes=sum(s["bytes"] for s in steps),evidence=score(k,context))
                if arm in traces[k]:
                    assert traces[k][arm]==row, (k,arm,"unstable command output")
                traces[k][arm]=row
                timings[k][arm].append(round(elapsed,3))
    return traces,timings


def model_inputs(pin, traces):
    skill=blob(pin,DIR/"skill_trial.md").decode().split("---",2)[2].strip()
    for n,(k,q) in enumerate(cases(pin).items()):
        packet="\n".join(x["stdout"] for x in traces[k]["card"]["steps"])
        prompt=q+"\n\nМатериалы:\n"+packet
        for name in (("card","skill") if n%2==0 else ("skill","card")):
            system=SYSTEM+("\n"+skill if name=="skill" else "")
            digest=sha256(json.dumps([system,prompt],ensure_ascii=False).encode()).hexdigest()
            yield k,name,system,prompt,digest


def model_trial(pin,traces,tmp):
    sys.path.insert(0,str(ROOT/"tools"))
    import m289_diagnostic as pilot
    pilot.verify_package()
    import runtime289
    result={}
    with runtime289.LocalProvider(tmp) as provider:
        for k,arm,system,prompt,digest in model_inputs(pin,traces):
            raw,usage=provider.complete(system,prompt)
            result.setdefault(k,{})[arm]=dict(raw=raw,usage=usage,digest=digest)
            print(k,arm,flush=True)
    return dict(model=runtime289.MODEL_SHA256,runtime=runtime289.RUNTIME_SHA256,answers=result)


def review(traces,responses,pin):
    packets=[]
    for k,arm,_,_,digest in model_inputs(pin,traces):
        row=responses["answers"][k][arm]
        assert row["digest"]==digest
        try:
            data=json.loads(row["raw"])
            answer=data["answer"] if set(data)=={"answer"} and isinstance(data["answer"],str) else ""
        except (ValueError,TypeError,KeyError):
            answer=""
        code=sha256((digest+"/review").encode()).hexdigest()[:10]
        packets.append(dict(case=k,code=code,question=cases(pin)[k],answer=answer or row["raw"]))
        print(k,arm,score(k,answer),row["usage"].get("prompt_tokens"))
    return sorted(packets,key=lambda item:(item["case"],item["code"]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("measure","generate","verify"))
    parser.add_argument("--snapshot")
    args=parser.parse_args()
    record=args.action=="measure"
    pin=(git("rev-parse","--verify","--end-of-options",(args.snapshot or "HEAD")+"^{commit}").decode().strip()
         if record else read("navigation.json")["snapshot"])
    with tempfile.TemporaryDirectory(prefix="sk-nav-checkpoint-") as temp:
        if args.action=="generate":
            traces=read("navigation.json")["pairs"]
            responses=model_trial(pin,traces,Path(temp))
            save("responses.json",responses)
            save("review.json",review(traces,responses,pin))
            return
        traces,times=transport_check(pin,Path(temp),5 if record else 1)
        if record:
            save("navigation.json",dict(snapshot=pin,pairs=traces,ms=times))
        else:
            assert traces==read("navigation.json")["pairs"]
            assert review(traces,read("responses.json"),pin)==read("review.json")
        for k,arms in traces.items():
            print(k,[(a,x["bytes"],all(x["evidence"]),median(times[k][a])) for a,x in arms.items()])


if __name__=="__main__":
    main()
