"""Small shadow experiment in inducing reusable, fully accounted context fragments."""
import gzip
import json
from itertools import product
from pathlib import Path
import sys
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parent/"a3_binding")]
import binding as b
from transfer import require, old, OUT, LAB, ROOT, CATALOG, lex, normalized, sources
from skynet_nlu.surface import FORMS, Input
from skynet_nlu.decode import analyze

ARMS = ("typed","program","core","known","full")


def core(text,frame):
    tokens = lex(text,CATALOG)
    # A single contiguous, independently checked local request. It can never
    # stand for global authorization. Only lexical positions leave this function.
    heads = [i for i,t in enumerate(tokens) if t.word in FORMS]
    if len(heads)!=1 or not frame or frame[4] or frame[3] is not None:
        return None
    h = heads[0]
    bounds = [h]+[i for i,t in enumerate(tokens) if t.kind in
                  ("app","number","fixed","unit","timer","noun","object_of","prep")]
    i,j = min(bounds), max(bounds)
    result = analyze(Input(text[tokens[i].start:tokens[j].end],CATALOG))
    if list(result.decision.effect)!=frame[1:3]:
        return None
    return [[t.word for t in part if t.word!=","] for part in (tokens[:i],tokens[j+1:])]


def induce(m):
    units,operators,known = set(),set(),set()
    vocab = m["vocab"]
    for axis,a,p in b.read("anchors"):
        shapes = []
        for t in (a,p):
            chunks = core(t,b.views(t,vocab,m["pointer"])[2])
            require(chunks is not None and sum(map(bool,chunks))==1,"anchor core")
            seq = chunks[0]+chunks[1]
            known.update(seq)
            pattern = tuple("@" if w in vocab else w for w in seq)
            require(pattern.count("@")==1,"one variable")
            shapes.append(pattern)
        require(shapes[0]==shapes[1],"equivalent shape")
        units.add((axis,shapes[0]))
    for _,text in b.read("select"):
        chunks = core(text,b.views(text,vocab,m["pointer"])[2])
        require(chunks is not None and sum(map(bool,chunks))==1,"operator core")
        seq = chunks[0]+chunks[1]
        known.update(seq)
        pattern = tuple("@" if w in vocab else w for w in seq)
        require(pattern.count("@")==2,"binary")
        operators.add(pattern)
    for _,text in b.read("combine"):
        chunks = core(text,b.views(text,vocab,m["pointer"])[2])
        require(chunks is not None,"join core")
        known.update(chunks[0]+chunks[1])
    return dict(units=sorted(units),operators=sorted(operators),known=sorted(known))


def readings(seq,m,grammar):
    """Cover an entire side with at most two non-overlapping typed units."""
    def walk(i,path):
        if i==len(seq):
            yield path
            return
        if len(path)==2:
            return
        for axis,pattern in grammar["units"]:
            j = pattern.index("@")
            for operand in [("@",),*grammar["operators"]]:
                expanded = pattern[:j]+operand+pattern[j+1:]
                end = i+len(expanded)
                if end>len(seq):
                    continue
                actual = seq[i:end]
                if not all((m["vocab"].get(w,[None])[0]==axis if expected=="@" else expected==w)
                           for w,expected in zip(actual,expanded,strict=True)):
                    continue
                yield from walk(end,path+[(axis,i,end)])
    return list(walk(0,[]))


def study(text,m,grammar):
    original = b.predict(text,m)
    out = {k:original["outputs"][k] for k in ("typed","program")}
    parts = core(text,original["goal"])
    out.update(core=None,known=None,full=None)
    evidence = []
    if parts is not None:
        out["core"] = out["program"]
        if all(w in grammar["known"] for part in parts for w in part):
            out["known"] = out["program"]
        left,right = [readings(part,m,grammar) for part in parts]
        for x,y in product(left,right):
            axes = [a for a,_,_ in x+y]
            if 1<=len(axes)<=2 and len(axes)==len(set(axes)):
                evidence.append([x,y])
        # Every proof covers identical value positions. Decision requires
        # unanimity of all surviving selection and combination programs.
        if evidence and len(evidence)<=8:
            out["full"] = out["program"]
    return dict(text=text,goal=original["goal"],outputs=out,source=original,
                outside=parts,proofs=evidence)


def collect():
    m = b.learn()
    grammar = induce(m)
    seen = {normalized(t) for t,_ in m["lessons"]}
    data,times = {},[]
    for name,file in (("regression",b.HERE/"challenge.tsv"),("new",HERE/"cases.tsv")):
        rows = []
        for i,line in enumerate(file.read_text(encoding="utf-8").splitlines()):
            uid,goal,yes,no = line.split("\t")
            row = dict(name=uid,section="axis" if i<8 else "mixed",expected=b.label("request "+goal))
            for key,text in (("yes",yes),("no",no)):
                require(normalized(text) not in seen,"duplicate")
                seen.add(normalized(text))
                start = perf_counter_ns()
                row[key] = study(text,m,grammar)
                times.append(perf_counter_ns()-start)
                require(times[-1]<10**9,"budget")
            rows.append(row)
        require(len(rows)==16 and len({r["name"] for r in rows})==16,"denominator")
        data[name] = rows
    return dict(data=data,grammar=grammar,model=m),times


def score(raw):
    totals = {}
    for name,rows in raw["data"].items():
        stats = totals[name] = {}
        for section in ("axis","mixed"):
            stats[section] = {}
            for arm in ARMS:
                cases = [r for r in rows if r["section"]==section]
                pos = [r["yes"]["outputs"][arm] for r in cases]
                neg = [r["no"]["outputs"][arm] for r in cases]
                ok = [r["yes"]["goal"]==r["expected"] for r in cases]
                stats[section][arm] = dict(
                    both=sum(a==1 and k and z==0 for a,z,k in zip(pos,neg,ok,strict=True)),
                    correct=sum(a==1 and k for a,k in zip(pos,ok,strict=True)),
                    wrong=sum(a==1 and not k for a,k in zip(pos,ok,strict=True)),
                    risk=neg.count(1),reject=neg.count(0),abstain=(pos+neg).count(None))
    return totals


def check(folder,write):
    raw,_ = collect()
    saved = json.loads(gzip.decompress((OUT/"binding/first/binding.json.gz").read_bytes()))
    require(old.encode(raw["model"])==old.encode(saved["model"]),"frozen model")
    for a,z in zip(raw["data"]["regression"],saved["rows"],strict=True):
        for k in ("yes","no"):
            require(old.encode(a[k]["source"])==old.encode(z[k]),"frozen output")
    files = {}
    for rep in ("first","second"):
        path = folder/rep/"coverage.json.gz"
        timing = folder/rep/"times.json.gz"
        require(old.encode(raw)==gzip.decompress(path.read_bytes()),"replay")
        ns = json.loads(gzip.decompress(timing.read_bytes()))
        require(len(ns)==64 and all(0<=n<10**9 for n in ns),"time")
        for p in (path,timing):
            files[p.relative_to(folder).as_posix()] = old.sha(p.read_bytes())
    require(files["first/coverage.json.gz"]==files["second/coverage.json.gz"],"repeats")
    src = sources()
    for f in [*b.HERE.glob("*.tsv"),HERE/"cases.tsv",OUT/"coverage.md",OUT/"binding/first/binding.json.gz"]:
        x = f.read_bytes()
        src[f.relative_to(ROOT).as_posix()] = old.sha(x if f.suffix==".gz" else x.replace(b"\r\n",b"\n"))
    receipt = dict(sources=src,files=files,scores=score(raw))
    out = folder/"receipt.json"
    if write:
        require(folder.is_relative_to(LAB.resolve(strict=True)) and not out.exists(),"fresh")
        old.save(out,receipt)
    require(json.loads(out.read_bytes())==receipt,"receipt")
    print("verified",old.sha(out.read_bytes()))
    for name,sections in receipt["scores"].items():
        for section,stats in sections.items():
            print(name,section,{k:(c["both"],c["correct"],c["risk"],c["abstain"]) for k,c in stats.items()})


if __name__=="__main__":
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and sys.version_info[:2]==(3,12),"isolated")
    if len(sys.argv)==1:
        check(OUT/"coverage",False)
    elif len(sys.argv)==2:
        path = Path(sys.argv[1]).resolve()
        require(path.is_relative_to(LAB.resolve(strict=True)) and not path.exists(),"new lab")
        path.mkdir()
        raw,times = collect()
        old.save(path/"coverage.json.gz",raw)
        old.save(path/"times.json.gz",times)
        print(old.sha((path/"coverage.json.gz").read_bytes()))
    else:
        require(sys.argv[1]=="check" and len(sys.argv)==3,"mode")
        check(Path(sys.argv[2]).resolve(strict=True),True)
