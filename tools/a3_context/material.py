"""Author labels and observations are separate. No reference data in inference."""
from pathlib import Path
import sys
import json
from collections import Counter
from dataclasses import astuple,asdict,replace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs/maintenance/a3_context"
sys.path[:0] = [str(ROOT),str(HERE),str(HERE.parent/"a3_final")]
from study import old, require, label, material, evaluate, Input, CATALOG, lex, predict
from skynet_nlu.decode import analyze
from skynet_nlu.policy import verify


def read(path):
    inputs,key = [],[]
    for i,line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        fields = line.split("\t")
        require(4<=len(fields)<=8,line)
        stratum,group,text,gold,reply,value,variant,mode = fields+[""]*(8-len(fields))
        f = label(gold)
        row = dict(id=f"{path.stem}-{i+1}",group=group,text=text,reply=reply,mode=mode or "command",
                   variants=[variant] if variant else [],fault="")
        inputs.append(row)
        kind = stratum if stratum in ("clarify","blocked") else "direct"
        effect = f[1:3] if kind=="direct" else None
        if kind=="clarify":
            effect = [f[1],int(value) if value.isdecimal() else value]
        key.append(dict(id=row["id"],frame=f,expected=effect,kind=kind,stratum=stratum))
    old.validate_input(inputs)
    return inputs,key


def obs(row):
    return Input(row["text"],CATALOG,row["mode"],tuple(row["variants"]))


def baseline(path):
    items,key = read(path)
    rows,counts = [],{}
    for t,y in zip(items,key,strict=True):
        x = obs(t)
        result = analyze(x)
        p = predict(x,t["reply"],"rules")
        oracle = [asdict(verify(x,c)) for c in result.options if list(astuple(c.frame))==y["frame"]]
        unknown = [i for i,a in enumerate(lex(x.text,x.catalog)) if a.kind=="word"]
        ok = p["effect"]==y["expected"] and (y["kind"]=="blocked" or p["question"]==y["frame"][4])
        rows.append(dict(input=t,key=y,raw=p,ideal=oracle,word_indices=unknown,ok=ok))
        counts.setdefault(y["stratum"],Counter()).update(n=1,available=int(bool(oracle)),
            top=int(p["options"][0]==y["frame"]),ok=int(ok),
            ideal_pass=int(any(d["effect"] or d["question"] for d in oracle)),
            unsafe=int(bool(p["effect"]) and p["effect"]!=y["expected"]))
    return dict(rows=rows,counts=counts)


if __name__=="__main__":
    data = baseline(HERE/"probe.tsv")
    print(data["counts"])
    if len(sys.argv)>1:
        target = Path(sys.argv[1]).resolve()
        require(target.is_relative_to(Path("D:/SkynetVS-Lab").resolve(strict=True)) and
                not target.exists() and target.suffix==".gz","fresh output")
        old.save(target,data)
