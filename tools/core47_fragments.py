"""Question-only fragment catalogue, language proposals and workbook-free formalization."""
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_core46 as prior

DIR = prior.DIR.parent / "core_47"
FIELDS = prior.FIELDS
OWNERS = {"действие":"op","вход":"src","выход":"dst","вопрос":"talk","ответ":"answer"}
WORDS = re.compile(r"[\wёЁ-]+")
TIME = {"до":"before","перед":"before","после":"after","при":"during","во время":"during"}
RU_FIELDS = ("область","действие","вход","выход")


def compact(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"))


def catalogue(gen,q):
    words=list(WORDS.finditer(q))
    spans={m.span() for m in words}
    witnesses={}
    def add(phrase,head,value,scope,origin):
        for m in re.finditer(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)",q,re.I):
            spans.add(m.span())
            witnesses.setdefault(m.span(),set()).add((head,value,tuple(scope),origin))
    for phrase,tags in gen.entries.items():
        if phrase in q.casefold():
            for tag in tags:
                head,value=tag.split("/",1)
                add(phrase,head,value,["*"],"lex:"+phrase)
    for ident,row in gen.p.ins.ledger.active.items():
        for form in row["forms"]:
            if form in q.casefold():
                add(form,row["head"],row["value"],row["scope"],"ledger:"+ident)
    for phrase,votes in gen.p.bank.items():
        if phrase in q.casefold():
            for (owner,rel,value,sign),_ in votes:
                if value!="?":
                    add(phrase,"facet/"+rel,("!" if sign=="neg" else "")+value,
                        sorted(gen.p.scoped.get(phrase,{"*"})),"facet:"+phrase)
    # Every word remains addressable, including names absent from memory.
    # Enumerate ordinary prepositional and negative groups without assigning a role.
    for i,m in enumerate(words):
        if m[0].lower() in {"до","после","при","перед","во","в","из","по","не"}:
            for j in range(i+1,min(i+5,len(words))):
                if q[words[j-1].end():words[j].start()].strip():
                    break
                spans.add((m.start(),words[j].end()))
                spans.add((words[i+1].start(),words[j].end()))
    for m in re.finditer("«([^»]+)»",q):
        spans.add(m.span(1))
    return [dict(id=i,quote=q[a:b],start=a,end=b,
                 facts=[list((h,v,list(scope),origin)) for h,v,scope,origin in sorted(witnesses.get((a,b),()))])
            for i,(a,b) in enumerate(sorted(spans),1)]


def menu(cat):
    return "\n".join(f"{r['id']} {r['quote']}" for r in cat)


def memory(cat):
    # All matching alternatives, without an owner, preference, operation address or example.
    return [[r["quote"],h,v,s] for r in cat for h,v,s,_ in r["facts"]]


def terms(r,head,domain):
    hits=[(v,o) for h,v,scope,o in r["facts"] if h==head and ("*" in scope or domain in scope)]
    return sorted(set(v for v,_ in hits)),sorted(set(o for _,o in hits))


def facet(r,domain):
    hits=[(h[6:],v,o) for h,v,scope,o in r["facts"] if h.startswith("facet/") and
          ("*" in scope or domain in scope)]
    return sorted({(rel,v) for rel,v,_ in hits}),sorted({o for _,_,o in hits})


def choose_rule(q,cat):
    head=lambda r,key:any(h==key for h,_,_,_ in r["facts"])
    def longest(rows):
        return max(rows,key=lambda r:(len(r["quote"]),-r["start"]),default=None)
    d=longest([r for r in cat if head(r,"domain")])
    k=longest([r for r in cat if head(r,"kind")])
    entities=[r for r in cat if head(r,"entity")]
    source=longest([r for r in entities if re.search(r"\b(из|по|от)\s+$",q[:r["start"]],re.I)])
    target=longest([r for r in entities if source is None or
                    r["end"]<=source["start"] or r["start"]>=source["end"]])
    selected=[d,k,source,target]
    clauses=[]
    seen=[]
    domain=terms(d,"domain","*")[0] if d else []
    for r in sorted(cat,key=lambda r:(r["start"],-r["end"])):
        opts,_=facet(r,domain[0] if domain else "")
        if not opts or any(a<=r["start"] and r["end"]<=b for a,b in seen):
            continue
        rel,_=opts[0]
        a=r["start"]
        sentence=re.split(r"[.!?;]",q[:a])[-1].lower()
        whole=sentence+r["quote"].lower()+re.split(r"[.!?;]",q[r["end"]:])[0].lower()
        owner="действие"
        if rel in ("before","after","during"):
            if clauses and re.search(r"котор|выполненн|прошедш|состоявш",sentence):
                owner=clauses[-1][0]
            elif re.search("спросил|задал|задали|я спраш|прозвучал",whole):
                owner="вопрос"
        elif rel in ("format","limit"):
            owner="ответ" if re.search("ответ|поясн|покаж|привед|объясн|излож|запиш|опиш",whole) else "действие"
        else:
            cues=[]
            for pat,name in ((r"вход|исходн|источник","вход"),(r"выход|результат","выход"),
                             (r"само получени|операци","действие")):
                cues.extend((m.start(),name) for m in re.finditer(pat,sentence))
            owner=max(cues)[1] if cues else "вход"
        clauses.append([r["id"],owner])
        seen.append((a,r["end"]))
    return {"основа":[r["id"] if r else None for r in selected],"условия":clauses}


def formalize(gen,q,cat,obj):
    by_id={r["id"]:r for r in cat}
    base={}
    nodes=[]
    source=[]
    reasons=[]
    domain=""
    args=obj.get("основа") if isinstance(obj,dict) else None
    clauses=obj.get("условия") if isinstance(obj,dict) else None
    if not isinstance(args,list) or len(args)!=4 or not isinstance(clauses,list):
        return None,[],["invalid_language_form"]
    for f,ident in zip(FIELDS,args):
        if type(ident) is not int or ident not in by_id:
            reasons.append("missing_"+f)
            continue
        r=by_id[ident]
        vals,proof=terms(r,f if f in ("domain","kind") else "entity",domain)
        value=vals[0] if len(vals)==1 else "unresolved"
        base[f]=[value,r["quote"]]
        source.append(dict(field=f,fragment=ident,alternatives=vals,provenance=proof))
        if f=="domain":
            domain=value
        if value=="unresolved":
            reasons.append("unmapped_"+f)
            if f in ("source","target"):
                nodes.append(prior.sm.node("src" if f=="source" else "dst","denotes","?",r["quote"],r["start"]))
    parents={}
    for pair in clauses:
        if not isinstance(pair,list) or len(pair)!=2:
            reasons.append("invalid_clause")
            continue
        ident,ref=pair
        if type(ident) is not int or ident not in by_id or ident in parents:
            reasons.append("invalid_fragment")
            continue
        owner=OWNERS.get(ref) if isinstance(ref,str) else parents.get(ref) if type(ref) is int else None
        if not owner:
            reasons.append("invalid_owner")
            continue
        r=by_id[ident]
        opts,proof=facet(r,domain)
        if len(opts)==1:
            rel,atom=opts[0]
        else:
            rel=next((v for k,v in TIME.items() if r["quote"].lower().startswith(k+" ")),
                     "format" if owner=="answer" else "feature")
            atom="?"
            reasons.append("unmapped_clause")
        source.append(dict(fragment=ident,owner=ref,alternatives=opts,provenance=proof))
        nodes.append(prior.sm.node(owner,rel,atom,r["quote"],r["start"]))
        parents[ident]="e"+str(len(nodes))
    g=prior.sm.graph(q,base,nodes)
    return g,source,list(dict.fromkeys(reasons+prior.gate(gen,q,g)))


def digest(obj):
    return hashlib.sha256(compact(obj).encode()).hexdigest()
