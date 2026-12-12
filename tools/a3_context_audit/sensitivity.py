"""Secondary analyses of the fixed fourth attempt. No parameter selection."""
from collections import Counter
import random
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "a3_context"))
from material import OUT, require, old, CATALOG
from tests import load, command, require_same
from skynet_context.relations import relation, VERBAL, GENITIVE
from skynet_nlu.surface import lex


def sensitivity():
    grid = load(OUT / "cross.json.gz")["rows"]
    rng = random.Random(3051)
    histogram = Counter()
    for _ in range(10000):
        count = 0
        for offset in (0, 50):
            order = list(range(50))
            rng.shuffle(order)
            count += sum(grid[(offset+i)*25+j%25]["correct"] for i,j in enumerate(order))
        histogram[str(count)] += 1
    items = load(OUT / "inputs.json")
    results = []
    counts = Counter()
    for word in ("начала", "урока", "собрания"):
        prefix = f"До {word} осталось 25 минут"
        tokens = lex(prefix, CATALOG)
        for sep in (" ", ", "):
            for i in range(50, 100):
                obs = items[i*4]
                ref = grid[i*25]
                text = prefix + sep + obs["text"].lower()
                p = command(dict(obs, text=text))
                if word=="начала" and sep==" ":
                    require(text==ref["text"], "alignment")
                    require_same(p,ref["record"],"replay")
                ok = p["calls"]==[ref["expected"]] and p["observed"]==ref["expected"] and p["success"] and not p["question"]
                require(ok or not p["calls"] and not p["success"] and not p["observed"], "effect")
                counts[word+sep] += int(ok)
                results.append(dict(text=text, source=obs["id"], expected=ref["expected"],
                                    verbal=bool(VERBAL.fullmatch(word)), genitive=bool(GENITIVE.fullmatch(word)),
                                    relation=relation(tokens), correct=ok, record=p))
    return dict(results=results, counts=dict(counts), histogram=dict(histogram),
                script=old.sha(Path(__file__).read_bytes().replace(b"\r\n", b"\n")),
                cross=old.sha((OUT / "cross.json.gz").read_bytes()))


if __name__=="__main__":
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode, "isolated")
    result = sensitivity()
    print(result["histogram"], result["counts"])
    if len(sys.argv)==2:
        path = Path(sys.argv[1]).resolve()
        require(path.is_relative_to(Path("D:/SkynetVS-Lab").resolve(strict=True)) and
                not path.exists() and path.suffix==".gz","new D output")
        old.save(path,result)
    else:
        require_same(result,load(OUT/"sensitivity.json.gz"),"sensitivity")
