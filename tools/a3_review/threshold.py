"""Additional frozen-score control for the A3.1 confidence floor. No new proposals."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"a3_final"))
from check_final import verify, assess, identical
from collect_final import load, old, OUT, require, material, dev, LAB
from study import evaluate, splits
from benchmarks import simulate


def comparison(items,key,data):
    groups = {}
    raw = data["desktop"]["raw"][799:]
    n = len(dev())
    end = n+len(material()[0])
    for name,batch,gold,rows,labels in (
            ("dev",dev(),splits()["dev"],data["dev"],raw[:n]),
            ("historical",*material(),data["controls"],raw[n:end]),
            ("series",items,key,data["rows"],raw[end:])):
        projected = []
        for x,r,(label,confidence) in zip(batch,rows,labels,strict=True):
            original = r["classifier"]
            p = dict(options=original["options"],question=original["question"],effect=original["effect"])
            if confidence<.35:
                p.update(question="",effect=None)
            out = simulate(p,x["fault"])
            require(not out["calls"] or out["calls"]==original["calls"],"no additional calls")
            projected.append(dict(id=x["id"],label=label,confidence=confidence,threshold=out))
        if name=="dev":
            exact = sum(p["threshold"]["frame"]==f for p,(_,_,f) in zip(projected,gold,strict=True))
            require(exact==10 and data["dev_exact"]["rules"]==15,"simple comparator")
            stats = dict(exact=exact,n=n)
        else:
            stats,_ = evaluate.metrics(batch,gold,projected,"threshold")
        groups[name] = dict(rows=projected,stats=stats)
    return groups


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    parser.add_argument("--seal",required=True)
    parser.add_argument("--key",required=True,type=Path)
    parser.add_argument("--key-hash",required=True)
    parser.add_argument("--output",type=Path)
    a = parser.parse_args()
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,"isolated")
    items,data,_ = verify(a.folder,a.seal)
    raw = a.key.read_bytes()
    require(old.sha(raw)==a.key_hash,"key")
    key = json.loads(raw)
    demo = (OUT/"inputs.json").read_bytes()==(a.folder/"inputs.json").read_bytes()
    if demo:
        require(raw==(OUT/"key.json").read_bytes(),"key bytes")
    assess(items,key,data,not demo)
    results = comparison(items,key,data)
    report = dict(seal=a.seal,key=a.key_hash,floor=.35,groups=results,
                  script=old.sha(Path(__file__).read_bytes().replace(b"\r\n",b"\n")))
    if a.output:
        require(a.output.resolve().is_relative_to(LAB.resolve(strict=True)) and
                not a.output.exists() and a.output.suffix==".gz","fresh output")
        old.save(a.output,report)
    elif demo:
        identical(report,load(OUT/"threshold.json.gz"),"floor")
    print({name:g["stats"] for name,g in results.items()})


if __name__=="__main__":
    main()
