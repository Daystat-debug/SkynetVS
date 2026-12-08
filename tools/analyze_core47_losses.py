"""Post hoc reachability of rubric spans and concepts in the frozen, question-only catalogue."""
import argparse
from collections import Counter
from difflib import SequenceMatcher
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_core47 as exp
from audit_linked_obligations import assertions


def possible(c,cat):
    domain=c["base"]["domain"][0]
    fields={}
    for f,(val,quote) in c["base"].items():
        alternatives=c.get("quotes",{}).get(f,[quote])
        candidates=[r for r in cat if r["quote"] in alternatives]
        mapped=[exp.lab.terms(r,f if f in ("domain","kind") else "entity",domain)[0] for r in candidates]
        fields[f]=dict(span=bool(candidates),mapped=any(v==[val] if val!="unresolved" else len(v)!=1 for v in mapped))
    edges=[]
    for n in c["nodes"]:
        if n["relation"]=="denotes":
            continue
        r=next((r for r in cat if (r["start"],r["end"])==(n["start"],n["end"])),None)
        expected=(n["relation"],("!" if n["negative"] else "")+n["value"])
        opts=exp.lab.facet(r,domain)[0] if r else []
        # Count attestation only; an unknown event can also receive a partial fallback.
        edges.append(dict(span=bool(r),mapped=opts==[expected]))
    return dict(fields=fields,edges=edges)


def oracle(gen,c,cat):
    """Post-run intervention: give the frozen formalizer the annotated roles and spans."""
    domain=c["base"]["domain"][0]
    chosen=[]
    for field in exp.P.FIELDS:
        value,quote=c["base"][field]
        quotes=c.get("quotes",{}).get(field,[quote])
        options=[r for r in cat if r["quote"] in quotes]
        if not options:
            return dict(exact=False,reason="span_absent")
        head=field if field in ("domain","kind") else "entity"
        row=next((r for r in options if exp.lab.terms(r,head,domain)[0]==[value]),options[0])
        chosen.append(row["id"])
    references={v:k for k,v in exp.lab.OWNERS.items()}
    clauses=[]
    for i,node in enumerate(c["nodes"],1):
        assert node["relation"]!="denotes"
        row=next((r for r in cat if (r["start"],r["end"])==(node["start"],node["end"])),None)
        if not row:
            return dict(exact=False,reason="span_absent")
        clauses.append([row["id"],references[node["owner"]]])
        references["e"+str(i)]=row["id"]
    obj={"основа":chosen,"условия":clauses}
    graph,_,reasons=exp.lab.formalize(gen,c["q"],cat,obj)
    return dict(exact=exp.P.assess(c,graph,reasons)["exact"],selection=obj,reasons=reasons)


def run(verify):
    report={}
    gen=exp.P.generator()
    for panel in ("diagnostic","calibration","control"):
        rows=exp.read(exp.DIR/(panel+"-scores.json.gz"))
        cases=exp.cases(panel)
        reach={k:possible(c,rows[k]["catalogue"]) for k,c in cases.items()}
        oracle_results={k:oracle(gen,c,rows[k]["catalogue"]) for k,c in cases.items() if not k.startswith("N")}
        pos=[r for k,r in reach.items() if not k.startswith("N")]
        counts={key:sum(all(f[key] for f in [*r["fields"].values(),*r["edges"]]) for r in pos)
                for key in ("span","mapped")}
        dist={}
        for arm in next(iter(rows.values()))["arms"]:
            reasons=Counter()
            for item in rows.values():
                reasons.update(item["arms"][arm]["host_decision"]["reasons"])
            dist[arm]=reasons
        edge_counts={}
        for arm in dist:
            numbers={}
            for k,c in cases.items():
                g=rows[k]["arms"][arm]["graph"]
                actual=assertions(g,c["q"]) if g else Counter()
                for path,n in assertions(exp.P.lab.gold(c),c["q"]).items():
                    rel,value,neg,*_=path[-1]
                    groups=[]
                    if k.startswith("N"):
                        if value=="?":
                            groups.append("unknown_negative")
                    else:
                        if neg:
                            groups.append("negated")
                        if rel in ("before","after","during"):
                            groups.append("temporal")
                        if len(path)>2:
                            groups.append("nested")
                    for group in groups:
                        hits=numbers.setdefault(group,dict(correct=0,total=0))
                        hits["correct"]+=min(n,actual[path])
                        hits["total"]+=n
            edge_counts[arm]=numbers
        raw=exp.read(exp.DIR/(panel+"-raw.json.gz"))
        verbatim={}
        comparisons={}
        pos_ids=[k for k in rows if not k.startswith("N")]
        for model in exp.MODELS:
            for other in ("rule","joint45",model+"-direct",model+"-thinking"):
                left=model+"-fragments"
                wins=[k for k in pos_ids if rows[k]["arms"][left]["exact"] and not rows[k]["arms"][other]["exact"]]
                losses=[k for k in pos_ids if not rows[k]["arms"][left]["exact"] and rows[k]["arms"][other]["exact"]]
                comparisons[left+"/"+other]=dict(wins=wins,losses=losses)
        for model in exp.MODELS:
            similar=[]
            for k,c in cases.items():
                if k.startswith("N"):
                    continue
                words=lambda s: exp.lab.WORDS.findall(s.casefold())
                q=words(c["q"])
                response=words(raw[model+"-prose"]["rows"][k]["output"])
                run=SequenceMatcher(None,q,response,autojunk=False).find_longest_match().size
                if run>=.8*len(q):
                    similar.append(k)
            verbatim[model]=similar
        report[panel]=dict(positive_catalogue=counts,details=reach,oracle=oracle_results,
                           host_refusals=dist,edge_counts=edge_counts,paired=comparisons,
                           prose_with_contiguous_80pct_of_question=verbatim)
    exp.save(exp.DIR/"losses.json.gz",report,verify)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify"))
    run(cli.parse_args().action=="verify")
