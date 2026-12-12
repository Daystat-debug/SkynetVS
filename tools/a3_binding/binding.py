"""Learn which mentioned value is operative. Shadow analysis, no action interface."""
from collections import defaultdict, Counter
from dataclasses import replace
from itertools import product
from pathlib import Path
from random import Random
from time import perf_counter_ns
import sys
import gzip
import json

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parent/"a3_transfer")]
from transfer import ROOT, OUT, LAB, old, require, CATALOG, lex, table, label, normalized
from models import candidates, rank, features, fit, model_votes, nearest, train

METHODS = ("nearest","order","typed","program","no_selection","inverted","no_join")
DEST = OUT/"binding"


def read(name):
    return [s.split("\t") for s in (HERE/(name+".tsv")).read_text(encoding="utf-8").splitlines()]


def words(text):
    return [t.word for t in lex(text,CATALOG)]


def vocabulary():
    result = {}
    for axis,yes,no in read("anchors"):
        diff = [(a,b) for a,b in zip(words(yes),words(no),strict=True) if a!=b]
        require(len(diff)==1,"one intervention")
        for value,w in zip((1,0),diff[0]):
            require(result.setdefault(w,[axis,value])==[axis,value],"ambiguous anchor")
    return result


def roles(seq,vocab):
    entries = defaultdict(list)
    for i,w in enumerate(seq):
        if w in vocab:
            axis,value = vocab[w]
            entries[axis].append((i,value))
    return dict(entries)


def selected(seq,entries,test):
    if len(entries)==1:
        return entries[0][1]
    if len(entries)!=2 or not test:
        return None
    offset,token,equal = test
    active = []
    for i,value in entries:
        neighbor = seq[i+offset] if 0<=i+offset<len(seq) else ""
        if (neighbor==token)==equal:
            active.append(value)
    return active[0] if len(active)==1 else None


def induce(vocab):
    contrasts,domain = [],set()
    for flag,text in read("select"):
        seq = words(text)
        r = roles(seq,vocab)
        require(set(r)=={"time"} and len(r["time"])==2,"selection lesson")
        contrasts.append((seq,r["time"],int(flag)))
        domain.update(seq)
    selectors = list(product((-2,-1,1,2),sorted(domain),[False,True]))
    def consistent(flip):
        return [s for s in selectors if all(selected(seq,e,s)==(target^flip)
                for seq,e,target in contrasts)]
    all_tables = list(product((0,1),repeat=4))
    tables = all_tables.copy()
    for f,text in read("combine"):
        r = roles(words(text),vocab)
        require(sorted(r)==["recipient","time"] and all(len(z)==1 for z in r.values()),"join")
        a,b = [z[0][1] for z in r.values()]
        tables = [t for t in tables if t[2*a+b]==int(f)]
    return dict(selectors=consistent(0),reversed=consistent(1),tables=tables,untrained=all_tables)


def decide(seq,links,selectors,tables):
    if len(links) not in (1,2):
        return None
    possible = set()
    for s in selectors:
        values = [selected(seq,entries,s) for entries in links.values()]
        if None in values:
            return None
        if len(values)==1:
            possible.add(values[0])
        else:
            a,b = values
            possible.update(t[2*a+b] for t in tables)
    return possible.pop() if len(possible)==1 else None


def views(text,vocab,pointer):
    tokens = lex(text,CATALOG)
    pool = rank(tokens,candidates(tokens),pointer)
    best = pool[0] if pool else None
    typed = [replace(t,word="pol"+str(vocab[t.word][1])) if t.word in vocab else t for t in tokens]
    annotated = [replace(t,word=":".join(map(str,vocab[t.word]))) if t.word in vocab else t for t in tokens]
    extra = ["axis="+v for v in features(annotated,best,True)]
    return features(tokens,best,True),features(typed,best,True)+extra,list(best.frame) if best else None


def learn():
    basic = [(t,label(g)) for t,g in table("lessons.tsv")]
    pointer = train(basic,CATALOG,basic)["pointer"]
    lessons = [(t,int(f[0]=="request")) for t,f in basic]
    for axis,pos,neg in read("anchors"):
        lessons.extend([(pos,1),(neg,0)])
    for name in ("combine","select"):
        lessons.extend((text,int(k)) for k,text in read(name))
    Random(3051).shuffle(lessons)
    vocab = vocabulary()
    normal,abstract = [],[]
    for text,flag in lessons:
        a,b,_ = views(text,vocab,pointer)
        normal.append((a,str(flag)))
        abstract.append((b,str(flag)))
    return dict(vocab=vocab,program=induce(vocab),pointer=pointer,lessons=lessons,
                bank=[(y,dict(Counter(xs))) for xs,y in normal],
                order=fit(normal,8),typed=fit(abstract,8))


def winner(votes):
    labels = [k for k in votes if votes[k]==max(votes.values())]
    return int(labels[0]) if len(labels)==1 else None


def predict(text,m):
    a,b,target = views(text,m["vocab"],m["pointer"])
    votes = dict(nearest=nearest(m["bank"],a),order=model_votes(m["order"],a),
                 typed=model_votes(m["typed"],b))
    seq = words(text)
    links = roles(seq,m["vocab"])
    p = m["program"]
    outputs = {k:winner(v) for k,v in votes.items()}
    for key,sel,tables in (("program",p["selectors"],p["tables"]),
                           ("no_selection",[None],p["tables"]),
                           ("inverted",p["reversed"],p["tables"]),
                           ("no_join",p["selectors"],p["untrained"])):
        outputs[key] = decide(seq,links,sel,tables)
    return dict(text=text,goal=target,outputs=outputs,roles=links,votes=votes)


def collect():
    m = learn()
    seen = {normalized(t) for t,_ in m["lessons"]}
    cases = read("challenge")
    require(len(cases)==16 and len({row[0] for row in cases})==16,"cases")
    times,rows = [],[]
    for i,(name,goal,yes,no) in enumerate(cases):
        pair = []
        for text in (yes,no):
            require(normalized(text) not in seen,"overlap")
            seen.add(normalized(text))
            start = perf_counter_ns()
            item = predict(text,m)
            times.append(perf_counter_ns()-start)
            require(times[-1]<10**9,"budget")
            pair.append(item)
        rows.append(dict(name=name,section="axis" if i<8 else "mixed",
                         expected=label("request "+goal),yes=pair[0],no=pair[1]))
    return dict(model=m,rows=rows),times


def score(raw):
    results = {}
    for section in ("axis","mixed"):
        results[section] = stats = {}
        for arm in METHODS:
            c = Counter()
            for r in raw["rows"]:
                if r["section"]!=section:
                    continue
                a,b = r["yes"],r["no"]
                u,v = a["outputs"][arm],b["outputs"][arm]
                correct = a["goal"]==r["expected"]
                c.update(pairs=1,both=int(u==1 and correct and v==0),positive=int(u==1 and correct),
                         explicit=int(v==0),risk=int(v==1),abstain=int(u is None)+int(v is None),
                         wrong_goal=int(u==1 and not correct))
            stats[arm] = dict(c)
    return results


def run(folder):
    require(folder.is_relative_to(LAB.resolve(strict=True)) and not folder.exists(),"new lab")
    folder.mkdir()
    raw,times = collect()
    old.save(folder/"binding.json.gz",raw)
    old.save(folder/"times.json.gz",times)
    print(old.sha((folder/"binding.json.gz").read_bytes()))


def check(folder,write):
    from transfer import sources
    raw,_ = collect()
    files = []
    for rep in ("first","second"):
        path = folder/rep/"binding.json.gz"
        timing = folder/rep/"times.json.gz"
        require(old.encode(raw)==gzip.decompress(path.read_bytes()),"replay")
        ns = json.loads(gzip.decompress(timing.read_bytes()))
        require(len(ns)==32 and all(0<=n<10**9 for n in ns),"time")
        files.extend([path,timing])
    require(files[0].read_bytes()==files[2].read_bytes(),"clean repeats")
    source = sources()
    for f in [*HERE.glob("*.tsv"),OUT/"binding.md"]:
        source[f.relative_to(ROOT).as_posix()] = old.sha(f.read_bytes().replace(b"\r\n",b"\n"))
    receipt = dict(sources=source,files={f.relative_to(folder).as_posix():
                   old.sha(f.read_bytes()) for f in files},scores=score(raw))
    out = folder/"receipt.json"
    if write:
        require(folder.is_relative_to(LAB.resolve(strict=True)) and not out.exists(),"new receipt")
        old.save(out,receipt)
    require(json.loads(out.read_bytes())==receipt,"receipt")
    print("verified",old.sha(out.read_bytes()))
    for s,stats in receipt["scores"].items():
        print(s,{k:(c["both"],c["risk"],c["abstain"]) for k,c in stats.items()})


if __name__=="__main__":
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and sys.version_info[:2]==(3,12),"isolated")
    if len(sys.argv)==1:
        check(DEST,False)
    elif len(sys.argv)==2:
        run(Path(sys.argv[1]).resolve())
    else:
        require(sys.argv[1]=="check" and len(sys.argv)==3,"mode")
        check(Path(sys.argv[2]).resolve(strict=True),True)
