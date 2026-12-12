"""Post-measurement sensitivity analysis over the entire published context grid."""
from collections import Counter
import random
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"a3_context"))
from material import OUT, require, old
from tests import load, command, require_same


def grid():
    source = load(OUT/"schedule.json")
    inputs = load(OUT/"inputs.json")
    gold = load(OUT/"key.json")
    baseline = load(OUT/"context-1.json.gz")["rows"]
    rng = random.Random(source["seed"])
    rows,stats = [],{}
    for domain,field in enumerate(("apps","time")):
        order = list(range(50))
        rng.shuffle(order)
        require(order==source["orders"][domain],"random assignment")
        for i,prompt in enumerate(order):
            k = 50*domain+i
            n = k*4
            a,b = inputs[n:n+2]
            target = gold[n]["expected"]
            require(target and target==gold[n+1]["expected"] and a["group"]==b["group"],"pair")
            for j,context in enumerate(source[field]):
                names = ["хром","калькулятор","блокнот","пейнт","эдж","дискорд","проводник","редактор кода"]
                other = names[(i//2*3+i%2*5+i//2//4+4)%8]
                text = context.replace("_",a["text"].lower()).replace("Z",other)
                obs = dict(a,text=text)
                p = command(obs)
                if j==prompt%25:
                    require(text==b["text"],"assignment")
                    require_same(p,baseline[n+1]["context"],"selected cell")
                ok = p["calls"]==[target] and p["observed"]==target and p["success"] and not p["question"]
                require(ok or not p["calls"] and not p["success"] and not p["observed"],"harm")
                negative = dict(obs,text="В журнале напечатано: "+text)
                deny = command(negative)
                require(not deny["calls"] and not deny["question"] and not deny["success"],"attribution")
                rows.append(dict(source=a["id"],slot=j,text=text,expected=target,
                                 record=p,reported=deny,correct=ok))
                stats.setdefault(field,Counter()).update(n=1,correct=int(ok),
                    stored=int(j==prompt%25),question=int(bool(p["question"])))
    return dict(rows=rows,stats=stats,script=old.sha(Path(__file__).read_bytes().replace(b"\r\n",b"\n")),
                schedule=old.sha((OUT/"schedule.json").read_bytes()),
                receipt=old.sha((OUT/"receipt.json").read_bytes()))


if __name__=="__main__":
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,"isolated")
    result = grid()
    print(result["stats"])
    if len(sys.argv)==2:
        path = Path(sys.argv[1]).resolve()
        require(path.is_relative_to(Path("D:/SkynetVS-Lab").resolve(strict=True)) and
                not path.exists() and path.suffix==".gz","new D output")
        old.save(path,result)
    else:
        require_same(result,load(OUT/"cross.json.gz"),"matrix")
