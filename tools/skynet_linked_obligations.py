"""A bounded graph over an inherited four-field question interpretation."""
from collections import Counter, defaultdict
from random import Random
import re

import skynet_learned_relation as linear
import skynet_gap_detection as prior

ROOTS={"op","src","dst","talk","answer"}
RELATIONS={"after","before","during","state","feature","format","limit","purpose","operand","agent","denotes"}
PARTS=("obligations","conversation","requirements")
TEMP={"до":"before","перед":"before","после":"after","при":"during"}
FIELDS={"src":"source","dst":"target"}


def node(owner,rel,atom,quote,start):
    return dict(owner=owner,relation=rel,value=atom.lstrip("!"),negative=atom.startswith("!"),
                quote=quote,start=start,end=start+len(quote))


def edges(graph):
    return sorted((e for part in PARTS for e in graph[part]),key=lambda e:int(e["id"][1:]))


def graph(q,base,nodes):
    base=dict(base or {})
    result=dict(base=base,obligations=[],conversation=[],requirements=[],unresolved=[])
    partitions={}
    for i,edge in enumerate(nodes,1):
        e=dict(edge,id=f"e{i}")
        assert q[e["start"]:e["end"]]==e["quote"] and e["quote"]
        assert e["relation"] in RELATIONS
        assert e["owner"] in ROOTS|{"unresolved"} or e["owner"] in partitions
        part=partitions.get(e["owner"],{"talk":"conversation","answer":"requirements"}.get(e["owner"],"obligations"))
        partitions[e["id"]]=part
        result[part].append(e)
        if e["value"]=="?" or e["owner"]=="unresolved":
            result["unresolved"].append(dict(node=e["id"],quote=e["quote"],start=e["start"],end=e["end"]))
            if e["relation"]=="denotes" and e["owner"] in FIELDS:
                base[FIELDS[e["owner"]]]=["unresolved",e["quote"]]
    result["status"]="complete" if (set(base)=={"domain","kind","source","target"} and
        not result["unresolved"] and all(v[0]!="unresolved" for v in base.values())) else "partial"
    return result


def signatures(g,cited):
    """Expand pointers, then erase node numbers and enumeration order."""
    paths={}
    rows=[]
    for e in edges(g):
        parent=paths.get(e["owner"],(e["owner"],))
        atom=("!" if e["negative"] else "")+e["value"]
        tail=(e["relation"],atom)
        if cited:
            tail+=(e["quote"],str(e["start"]),str(e["end"]))
        paths[e["id"]]=parent+tail
        rows.append(parent+tail)
    return sorted(rows)


def toks(q):
    return list(linear.TOKEN.finditer(q))


def word_features(ts,i):
    features=["bias"]
    for delta in range(-2,3):
        j=i+delta
        w=ts[j][0].casefold() if 0<=j<len(ts) else "#"
        features.extend((f"{delta}:{w}",f"{delta}:stem={w[:4]}",f"{delta}:end={w[-2:]}"))
    return features


def span_features(q,span,earlier):
    a,b=span
    left=[m[0].casefold() for m in toks(q[:a])][-8:][::-1]
    right=[m[0].casefold() for m in toks(q[b:])][:7]
    words=[m[0].casefold() for m in toks(q[a:b])]
    fs={"bias","text="+" ".join(words),"first="+words[0],"last="+words[-1],
        "count="+str(min(len(earlier),3))}
    for w in words:
        fs.update(("w="+w,"stem="+w[:5]))
    for side,context in (("l",left),("r",right)):
        for i,w in enumerate(context):
            fs.update((side+str(i)+"="+w[:5],side+"="+w[:5]))
        fs.add(side+"pair="+"/".join(w[:5] for w in context[:2]))
    if earlier:
        fs.add("previous="+earlier[-1]["relation"])
    return sorted(fs)


def tag_rows(q,nodes):
    labels={}
    ts=toks(q)
    for e in nodes:
        indices=[i for i,t in enumerate(ts) if t.start()>=e["start"] and t.end()<=e["end"]]
        assert indices and ts[indices[0]].start()==e["start"] and ts[indices[-1]].end()==e["end"]
        labels.update({i:"B" if i==indices[0] else "I" for i in indices})
    return [(word_features(ts,i),labels.get(i,"O")) for i in range(len(ts))]


def owner_tag(owner,i):
    return "back"+str(i-int(owner[1:])) if re.fullmatch(r"e\d+",owner) else owner


def fit(rows):
    data=defaultdict(list)
    memory=defaultdict(Counter)
    for row in rows:
        q,ns=row["q"],row["nodes"]
        data["boundary"].extend(tag_rows(q,ns))
        for i,e in enumerate(ns,1):
            fs=span_features(q,(e["start"],e["end"]),ns[:i-1])
            target=(owner_tag(e["owner"],i),e["relation"],e["value"],"neg" if e["negative"] else "pos")
            memory[e["quote"].casefold()][tuple(target)]+=1
            for key,y in zip(("owner","relation","value","polarity"),target):
                data[key].append((fs,y))
    rng=Random(44)
    heads={}
    for key,samples in sorted(data.items()):
        trainer=linear.Trainer()
        for _ in range(24):
            rng.shuffle(samples)
            for x,y in samples:
                trainer.observe(x,y)
        heads[key]=trainer.finish()
    bank={s:[[list(v),n] for v,n in sorted(counts.items(),key=lambda z:(-z[1],z[0]))] for s,counts in memory.items()}
    return dict(heads=heads,bank=bank,seed=44,epochs=24)


def winner(head,features,allowed=None):
    scores=linear.scores(head,features)
    labels=allowed if allowed is not None else set(scores)|{"O"}
    return min(labels,key=lambda k:(-scores[k],k))


def tag_spans(q,head):
    ts=toks(q)
    result=[]
    start=None
    for i,t in enumerate(ts):
        tag=winner(head,word_features(ts,i),("B","I","O"))
        if tag!="I" and start is not None:
            result.append((start,ts[i-1].end()))
            start=None
        if tag!="O" and start is None:
            start=t.start()
    if start is not None:
        result.append((start,ts[-1].end()))
    return result


def residual(text):
    return re.sub(r"^(?:(?:до|перед|после|при|во время|не)\s+)", "",text.casefold())


class Parser:
    def __init__(self,inspector,params):
        self.ins=inspector
        self.bank=dict(params["bank"])
        self.scoped={}
        for r in inspector.ledger.active.values():
            if r["head"]=="context":
                for prep,rel in TEMP.items():
                    for form in r["forms"]:
                        phrase=prep+" "+form
                        self.bank.setdefault(phrase,[[["op",rel,r["value"].replace(" ","_"),"pos"],1]])
                        self.scoped.setdefault(phrase,set()).update(r["scope"])
        self.heads=params["heads"]
        self.support=defaultdict(set)
        for phrase,uses in params["bank"].items():
            for target,_ in uses:
                if target[2]!="?":
                    self.support[residual(phrase)].add(target[2])
        self.licensed=set(inspector.known)|inspector.forms
        self.words={w.casefold() for s in self.licensed for w in s.split()}

    def open_slots(self,q,domain):
        """Keep literal unlicensed fillers at bounded argument or event positions."""
        output=[]
        for phrase,left,right,a,b in self.ins.chunks(q):
            text=phrase.casefold()
            ws=text.split()
            if len(ws)>5 or not ws:
                continue
            conflict=text in self.ins.forms and len(self.ins.ledger.senses(text,domain))!=1
            if left in TEMP:
                if text in self.support or text in self.ins.ctx_known or self.ins.ledger.senses(text,domain):
                    continue
                pre=re.search(r"(?<!\w)"+re.escape(left)+r"\s+$",q[:a],re.I)
                if pre and any(w not in self.ins.words for w in ws):
                    output.append(node("op",TEMP[left],"?",q[pre.start():b],pre.start()))
            elif (left in ("из","kind") or conflict) and (conflict or
                    text not in self.licensed and (left=="из" or any(w not in self.ins.words|self.words for w in ws))):
                if text in self.bank or any(prior.acquisition.contains(text,s) for s in self.bank):
                    continue
                owner="src" if left=="из" or conflict else "dst"
                output.append(node(owner,"denotes","?",phrase,a))
        for m in re.finditer(r"(?<!\w)в стиле [\w-]+(?: [\w-]+){0,3}(?=[.!?;,]|$)",q,re.I):
            if m[0].casefold() not in self.bank:
                output.append(node("answer","format","?",m[0],m.start()))
        # A registered competing/pending name is not a license to pick one of its senses.
        for phrase in sorted(self.ins.forms):
            if len(self.ins.ledger.senses(phrase,domain))!=1:
                for m in re.finditer(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)",q,re.I):
                    output.append(node("src","denotes","?",m[0],m.start()))
        for m in re.finditer("«([^»]+)»",q):
            if m[1].casefold() not in self.licensed:
                before=q[:m.start()].casefold().split()
                owner="src" if before and before[-1] in ("из","по","от") else "dst"
                output.append(node(owner,"denotes","?",m[1],m.start(1)))
        return output

    def known_spans(self,q,domain):
        spans=set()
        for phrase in self.bank:
            if phrase not in q.casefold() or phrase in self.scoped and domain not in self.scoped[phrase]:
                continue
            for m in re.finditer(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)",q,re.I):
                spans.add(m.span())
        return spans

    def decode(self,q,raw,domain,mode):
        if mode=="quad":
            return graph(q,raw,[])
        known=self.known_spans(q,domain)
        learned=set(tag_spans(q,self.heads["boundary"])) if mode=="linked" else set()
        open_nodes=self.open_slots(q,domain)
        forced={(e["start"],e["end"]):e for e in open_nodes}
        # Whole open arguments, then longest exact evidence, then learned segment bounds.
        ordered=sorted(set(forced)|known|learned,key=lambda s:(s not in forced,s not in known,s[0]-s[1],s))
        chosen=[]
        for a,b in ordered:
            if not any(a<y and b>x for x,y in chosen):
                chosen.append((a,b))
        ns=[]
        for i,(a,b) in enumerate(sorted(chosen),1):
            quote=q[a:b]
            if (a,b) in forced:
                ns.append(forced[a,b])
                continue
            phrase=quote.casefold()
            votes=self.bank.get(phrase,[]) if phrase not in self.scoped or domain in self.scoped[phrase] else []
            if mode=="flat":
                (owner,rel,value,pol),_=votes[0]
                # Simple readout assigns the most frequent full training tuple to the exact fragment.
            else:
                fs=span_features(q,(a,b),ns)
                owner=winner(self.heads["owner"],fs,ROOTS|{"back"+str(n) for n in range(1,5)})
                rel=winner(self.heads["relation"],fs,RELATIONS)
                pol=winner(self.heads["polarity"],fs,("neg","pos"))
                allowed={v[2] for v,_ in votes} or self.support.get(residual(phrase),set())
                value=winner(self.heads["value"],fs,allowed) if allowed else "?"
            if owner.startswith("back"):
                parent=i-int(owner[4:])
                owner=f"e{parent}" if parent>0 else "unresolved"
            ns.append(node(owner,rel,("!" if pol=="neg" else "")+value,quote,a))
        return graph(q,raw,ns)
