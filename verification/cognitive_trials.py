"""Open lab runner. Workers see no row identifiers or expected outcomes."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from frame_trials import require,local


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def batch(worker,items):
    cmd = [sys.executable,"-I","-S","-B","-X","utf8",str(HERE/worker)]
    raw = json.dumps(items,ensure_ascii=False).encode()
    run = subprocess.run(cmd,input=raw,capture_output=True,timeout=60,check=True)
    rows = json.loads(run.stdout)
    require(len(rows)==len(items))
    return rows


def save(stage,files,report):
    stand = local(Path(sys.argv[1]))
    uid = sys.argv[2]
    require(re.fullmatch("[0-9a-f]{12}",uid))
    path = stand/f"cognitive-{stage}-{uid}.json"
    pins = {f:digest(HERE/f) for f in files}
    data = dict(stage=stage,files=pins,**report)
    with path.open("xb") as f:
        f.write((json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print(report["summary"])
    print(digest(path),path)


def phase1():
    items = json.loads((HERE/"cognitive_open.json").read_bytes())
    texts = [x["text"] for x in items]
    rows = batch("cognitive_language.py",texts)
    require(rows==batch("cognitive_language.py",texts[::-1])[::-1])
    summary = dict(gold=0,proposed=0,hits=0,greedy_hits=0,exact=0,greedy_exact=0,false_unique=0)
    for x,row in zip(items,rows,strict=True):
        expected = x["gold"]
        actual = [c["tree"] for c in row["candidates"]]
        summary["gold"] += len(expected)
        summary["proposed"] += len(actual)
        summary["hits"] += sum(a in expected for a in actual)
        summary["greedy_hits"] += sum(a in expected for a in actual[:1])
        summary["exact"] += sorted(map(str,expected))==sorted(map(str,actual))
        summary["greedy_exact"] += expected==actual[:1]
        summary["false_unique"] += row["selected"] is not None and expected!=actual[:1]
    save(1,["cognitive_language.py","cognitive_trials.py","cognitive_open.json","frames.py",
            "../src/skynet/temporal.py"],dict(rows=rows,summary=summary))


if __name__=="__main__":
    phase1()
