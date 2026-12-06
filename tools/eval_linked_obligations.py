"""Core 0.44. Text-only expressive ceiling, gated fitting and frozen replay."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_fragment_materiality as prev
import skynet_linked_obligations as sm

DIR=prev.DIR.parent/"core_44"
read,save=prev.read,prev.save
ARMS=("quad","flat","linked","manual")


def lines(name):
    for line in (DIR/(name+".txt")).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            yield line.split("|")


def annotated(ident,marked):
    base=prev.old.previous.lab.annotated(marked)
    text=base["q"]
    ns=[]
    pieces=[]
    cursor=0
    for m in re.finditer(r"\{([^:{}]+):([^:{}]+):([^:{}]+):([^{}]+)\}",text):
        pieces.append(text[cursor:m.start()])
        owner,rel,value,quote=m.groups()
        ns.append(sm.node(owner,rel,value,quote,sum(map(len,pieces))))
        pieces.append(quote)
        cursor=m.end()
    q="".join(pieces)+text[cursor:]
    assert not re.search(r"[<>{}]",q) and all(e["quote"]!=q for e in ns)
    if base["hint"]:
        assert all(v[1] in q for v in base["hint"].values())
    return dict(id=ident,q=q,base=base["hint"],nodes=ns)


def panel(name):
    return [annotated(i,s) for i,s in lines(name)]


def history():
    labels=dict(lines("history"))
    result=[]
    for c in prev.panel("history"):
        ns=[]
        for spec,quote in zip(labels[c["id"]].split(),c["facets"],strict=True):
            owner,rel,value=spec.split(".")
            ns.append(sm.node(owner,rel,value,quote,c["q"].index(quote)))
        result.append(dict(id=c["id"],q=c["q"],base=c["hint"],nodes=sorted(ns,key=lambda e:e["start"]),
                           quotes=c["quotes"]))
    assert len(result)==len(labels)==43
    return result


def gold(c):
    return sm.graph(c["q"],c["base"],c["nodes"])


def roots(g):
    return tuple((f,g["base"].get(f,[None])[0]) for f in ("domain","kind","source","target"))


def evidence(g):
    return Counter((e["quote"],e["start"],e["end"]) for e in sm.edges(g))


def oracle_tests():
    pairdata={c["id"]:gold(c) for c in panel("pairs")}
    tested={}
    for pair,question,left,right in lines("probes"):
        a,b=pairdata[pair+"a"],pairdata[pair+"b"]
        assert roots(a)==roots(b)
        pa,pb=[{"/".join(path) for path in sm.signatures(g,False)} for g in (a,b)]
        assert left in pa-pb and right in pb-pa,(pair,pa,pb)
        projected=lambda g:sorted((e["relation"],e["value"],e["negative"]) for e in sm.edges(g))
        tested[pair]=dict(query=question,expected=[left,right],left=sorted(pa),right=sorted(pb),
                          same_unattached_atoms=projected(a)==projected(b))
    equivalents={}
    for c in panel("equivalents"):
        a=gold(c)
        b=pairdata[c["id"]]
        assert roots(a)==roots(b) and sm.signatures(a,False)==sm.signatures(b,False)
        equivalents[c["id"]]=a
    assert len(tested)==12 and len(equivalents)==3
    assert sum(v["same_unattached_atoms"] for v in tested.values())>=6
    return dict(pairs=tested,manual_graphs=pairdata,paraphrases=equivalents)


def audit():
    corpus={n:panel(n) for n in ("train","pairs","single","negative","equivalents")}
    assert [len(corpus[n]) for n in ("pairs","single","negative")]==[24,24,12]
    texts=[r["q"].casefold() for rs in corpus.values() for r in rs]
    assert len(texts)==len(set(texts))
    hist=history()
    old_texts={c["q"].casefold() for c in hist+prev.dialogue_cases()+prev.panel("transfer")+
               prev.old.training_queries()+prev.old.cases("transfer")}
    assert not set(texts)&old_texts
    for n,rows in corpus.items():
        for c in rows:
            g=gold(c)
            if n!="train":
                assert (g["status"]=="partial")== (n=="negative")
            for e in sm.edges(g):
                assert re.fullmatch(r"[a-z][a-z0-9_]*|\?",e["value"])
                assert len(sm.toks(e["quote"]))<=11 and c["q"][e["start"]:e["end"]]==e["quote"]
    assert sum(len(c["nodes"])>1 for c in corpus["pairs"]+corpus["single"])>=16
    return {n:len(rs) for n,rs in corpus.items()}


def weights(folder,record):
    # Inspect only the completion receipt and the digest, never the control labels.
    gate=read(folder/"gate.json")
    if not (gate["pairs"]==12 and gate["paraphrases"]==3 and gate["scope_collisions"]>=6 and
            gate["sha256"]==hashlib.sha256((folder/"ceiling.json.gz").read_bytes()).hexdigest()):
        raise ValueError("Manual expressivity gate not satisfied")
    params=sm.fit(panel("train"))
    save(folder,"model.json.gz",params,record)


def inspector():
    journals=[read(prev.old.DIR/"states.json.gz")["targeted"],read(prev.DIR/"states.json.gz")["learned"]]
    return prev.inspector(journals[0]+journals[1])


def grade(graph,expected,c):
    base=all(f in graph["base"] and graph["base"][f][0]==v and
             graph["base"][f][1] in c.get("quotes",{}).get(f,[s]) for f,(v,s) in expected["base"].items())
    want,actual=sm.signatures(expected,True),sm.signatures(graph,True)
    overlap=sum((Counter(actual)&Counter(want)).values())
    full=base and actual==want and graph["status"]==expected["status"]
    accepted=graph["status"]=="complete"
    req=lambda g:Counter((u["quote"],u["start"],u["end"]) for u in g["unresolved"])
    replaced=sum(v=="unresolved" and f in graph["base"] and graph["base"][f][0] not in ("unknown","unresolved")
                 for f,(v,_) in expected["base"].items())
    return dict(base=base,base_accepted=base and accepted,accepted=accepted,full=full,correct_accepted=accepted and full,
                wrong_accepted=accepted and not full,paths_hit=overlap,paths_expected=len(want),
                spans_hit=sum((evidence(expected)&evidence(graph)).values()),
                unresolved_replaced=replaced,
                unresolved_hit=sum((req(expected)&req(graph)).values()),
                unresolved_expected=len(expected["unresolved"]))


def evaluate(folder,record):
    params=read(folder/"model.json.gz")
    ins=inspector()
    parser=sm.Parser(ins,params)
    outputs={}
    for c in panel("pairs")+panel("single")+panel("negative")+history():
        raw,domain=ins.decode(c["q"])
        base=raw["hint"] if raw else None
        expected=gold(c)
        results={}
        for arm in ARMS:
            g=expected if arm=="manual" else parser.decode(c["q"],base,domain,arm)
            results[arm]=dict(graph=g,score=grade(g,expected,c))
        outputs[c["id"]]=dict(q=c["q"],raw_proposal=raw,arms=results)
    save(folder,"structures.json.gz",outputs,record)
    return outputs


def summarize(outputs):
    panels={"positive":panel("pairs")+panel("single"),"negative":panel("negative"),"history":history()}
    out={}
    for arm in ARMS:
        summary={}
        for label,rows in panels.items():
            total=Counter()
            categories=Counter()
            errors=[]
            for c in rows:
                item=outputs[c["id"]]["arms"][arm]
                total.update(item["score"])
                if not item["score"]["full"]:
                    errors.append(c["id"])
                expected=gold(c)
                sig=set(sm.signatures(item["graph"],True))
                for path in sm.signatures(expected,True):
                    k={"talk":"conversation","answer":"requirements"}.get(path[0],"operation")
                    categories[k+"_expected"]+=1
                    categories[k+"_hit"]+=path in sig
            summary[label]=dict(n=len(rows),scores=total,paths=categories,errors=errors)
        pairs={}
        for pair,*_ in lines("probes"):
            both=[outputs[pair+side]["arms"][arm] for side in "ab"]
            diff=sm.signatures(both[0]["graph"],False)!=sm.signatures(both[1]["graph"],False)
            pairs[pair]=dict(different=diff,both=diff and all(v["score"]["correct_accepted"] for v in both))
        summary["pairs"]=pairs
        summary["both_correct"]=sum(r["both"] for r in pairs.values())
        out[arm]=summary
    return out


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step",choices=("audit","ceiling","fit","evaluate"))
    cli.add_argument("action",choices=("record","verify"),nargs="?",default="verify")
    cli.add_argument("folder",type=Path,nargs="?",default=DIR)
    args=cli.parse_args()
    record=args.action=="record"
    if args.step=="audit":
        print(audit())
    elif args.step=="ceiling":
        ceiling=oracle_tests()
        save(args.folder,"ceiling.json.gz",ceiling,record)
        gate=dict(pairs=len(ceiling["pairs"]),paraphrases=len(ceiling["paraphrases"]),
                  scope_collisions=sum(v["same_unattached_atoms"] for v in ceiling["pairs"].values()),
                  sha256=hashlib.sha256((args.folder/"ceiling.json.gz").read_bytes()).hexdigest())
        save(args.folder,"gate.json",gate,record)
    elif args.step=="fit":
        weights(args.folder,record)
    else:
        results=evaluate(args.folder,record)
        save(args.folder,"summary.json",summarize(results),record)
