"""Export just the runtime, plus open controls in a separate directory."""
import json
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DOC = ROOT / "docs/desktop/safe-learning"
V = HERE.relative_to(ROOT)
sys.path.insert(0, str(HERE))
from pack import save, encode


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def export(dest):
    index = (DOC / "runtime.json").read_bytes().replace(b"\r\n", b"\n")
    dest.mkdir()
    for name, pin in json.loads(index).items():
        target = dest / name
        if not target.resolve().is_relative_to(dest.resolve()):
            raise ValueError("outside runtime")
        data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        if sha256(data).hexdigest() != pin:
            raise ValueError(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(data)
    (dest / "runtime.json").write_bytes(index)
    return sha256(index).hexdigest()


def trial(dest):
    dest.mkdir()
    root = dest / "runtime"
    pin = export(root)
    cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", root / V / "entry.py"]
    cases = {}

    def check(name, data, ok=False, stamp=pin, reuse=None):
        source, out = dest / (name+".json"), dest / (reuse or name)
        source.write_bytes(data if isinstance(data, bytes) else encode(data))
        test = subprocess.run([*cmd, source, out, stamp], capture_output=True)
        if ok:
            assert test.returncode == 0, test.stderr
            signature = digest(out / "answer.json")
            receipt = json.loads((out / "receipt.json").read_bytes())
            assert receipt == dict(answer=signature, runtime=pin, request=digest(source))
            cases[name] = receipt
            return json.loads((out / "answer.json").read_bytes())
        assert test.returncode != 0 and b"Rejected." in test.stderr
        if reuse:
            assert cases[reuse]["answer"] == digest(out / "answer.json")
            assert cases[reuse] == json.loads((out / "receipt.json").read_bytes())
        else:
            assert not out.exists()
        cases[name] = "rejected"

    example = {"events": [{"text": "Папка Река суха.", "positive": ["Папка Река суха."],
                            "query": "Папка Река суха?"}, {"text": "Теперь условия Б.",
                            "query": "Папка Река суха?"}]}
    result = check("prefix", example, True)
    assert [s["answer"]["state"] for s in result["steps"]] == ["yes", "insufficient"]
    transfer = json.loads((DOC / "scope-first.json").read_bytes())["events"]
    tested = check("rescope", dict(events=transfer), True)
    assert tested["steps"][-1]["answer"]["state"] == "insufficient"
    assert tested["steps"][-1]["total"] == 7
    assert tested["book"][0]["session"]["tree"] == tested["book"][1]["session"]["tree"]
    prior = dict(weights=[1]*15, budget=3)
    plan = check("plan", prior, True)
    assert len(plan["fixed"]) == 3 and plan["tree"]
    check("reuse", prior, reuse="prefix")
    check("digest", prior, stamp="0"*64)
    check("key", dict(prior, target=3))
    check("flip", dict(prior, flip=1))
    check("boolean", dict(prior, weights=[True]*15))
    check("budget", dict(prior, budget=7))
    check("duplicate", b'{"events":[],"events":[{"text":""}]}')
    check("nested", b'{"events":[{"text":"","text":""}]}')
    check("label", {"events": [{"text": "", "expected": True}]})
    check("structure", {"events": [{"text": "", "positive": [{"goal": True}]}]})
    check("length", {"events": [{"text": "a"*401}]})
    check("not-replacement", {"events": [{"text": "Папка. " + "п"*400}]})
    check("not-target", {"events": [{"text": "Заменяю правило из урока 19. " + "п"*400}]})
    check("long-formula", {"events": [{"text": "В первом уроке я ошибся. " + "п"*401}]})
    check("long-prefix", {"events": [{"text": "В первом уроке я ошибся. " + "п"*400}]}, True)
    with (root / V / "planner.py").open("ab") as out:
        out.write(b"\n")
    check("mutation", example)
    save(dest / "entry-tests.json", cases)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    opt, path = sys.argv[1:]
    if opt == "export":
        print(export(Path(path)))
    elif opt == "test":
        trial(Path(path))
    else:
        raise SystemExit("use export or test")
