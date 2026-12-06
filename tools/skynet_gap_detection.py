"""Question-only lab policies. No operator cards, evaluation IDs or gold inputs."""
from functools import lru_cache
import re

import skynet_concept_acquisition as acquisition

TOKEN = re.compile(r"\w+|[^\w\s]")
TEMPORAL = {"при":"during", "после":"after", "до":"before", "перед":"before", "без":"without"}
PREPS = set("из от к по для в во на под между над с со у за о об через".split())
BREAK = set("как какой какая какое какие каким какими каковы где чем что чему это именно ли и а но если когда чтобы который которая которое которые или либо".split())
FRAMING = set("интересуют интересует относится зависит задаёт определяет определяют записано записаны нужен нужна нужно".split())
GOVERNORS = {"kind","из","от","к","для","по","на","в"}
CONTENT = re.compile(r"^\w+$")


def tokens(q):
    return [(m[0].casefold(),m.start(),m.end()) for m in TOKEN.finditer(q)]


def entries(ledger, head):
    return [r for r in ledger.active.values() if r["head"]==head]


def all_meanings(q, lexicon):
    return {tag for phrase,tags in lexicon.items() if acquisition.contains(q,phrase) for tag in tags}


def sense(hint, context=None):
    return dict(hint=hint, context=context) if hint else None


class Inspector:
    def __init__(self, ledger, frozen, known_context, old_ids):
        self.ledger, self.frozen = ledger, frozen
        self.original = acquisition.Reader(ledger_view(ledger, old_ids),"sequential",frozen)
        self.old_ids = old_ids
        self.domain = {}
        self.cues = set()
        self.known = set()
        for phrase,tags in frozen.bank["entries"].items():
            for tag in tags:
                head,label = tag.split("/")
                if head=="domain":
                    self.domain.setdefault(phrase,set()).add(label)
                if head=="kind":
                    self.cues.add(phrase)
                self.known.add(phrase)
        for row in entries(ledger,"domain"):
            for phrase in row["forms"]:
                self.domain.setdefault(phrase,set()).add(row["value"])
        self.ctx_known = {re.sub(r"^(при|после|до|перед|без)\s+","",s.casefold()) for s in known_context}
        self.words = {w for x in acquisition.old.examples(4) for w,_,_ in tokens(x["q"])}
        self.words.update(w for s in known_context for w,_,_ in tokens(s))
        self.forms = {f for r in [*ledger.active.values(),*ledger.pending.values()] for f in r["forms"]}

    @lru_cache(maxsize=256)
    def reader(self, domain):
        allowed = {i for i,r in self.ledger.active.items()
                   if r["head"]!="context" and (domain in r["scope"] or "*" in r["scope"])}
        return acquisition.Reader(ledger_view(self.ledger,allowed),"sequential",self.frozen)

    def decode(self,q):
        original = self.original.predict(q,0.60)
        domains = all_meanings(q,self.domain)
        domain = next(iter(domains)) if len(domains)==1 else original["domain"][0] if original else None
        context = None
        core_q = q
        entity_hit = False
        for ident,row in self.ledger.active.items():
            if ident in self.old_ids or domain not in row["scope"]:
                continue
            for phrase in row["forms"]:
                if not acquisition.contains(q,phrase):
                    continue
                if row["head"]=="context":
                    pattern = r"(?<!\w)("+"|".join(TEMPORAL)+r")\s+("+re.escape(phrase)+r")(?!\w)"
                    m = re.search(pattern,q,re.I)
                    if m:
                        current = [TEMPORAL[m[1].casefold()]+"/"+row["value"],m[2]]
                        if context and current!=context:
                            return None,domain
                        context = current
                        core_q = core_q.replace(m[0]," ",1)
                else:
                    entity_hit = True
        reader = self.reader(domain) if entity_hit else self.original
        hint = reader.predict(core_q,0.60) if entity_hit or context else original
        return sense(hint,context),domain

    @lru_cache(maxsize=4096)
    def lexical(self, text):
        phrase=text.casefold()
        if phrase in self.known:
            return True
        words=phrase.split()
        return any(len(other)==len(words) and all(acquisition.relation.word_score(a,b)>=0.87
                   for a,b in zip(words,other)) for other in (s.split() for s in self.known))

    def chunks(self,q):
        ts=tokens(q)
        boundaries={}
        # Typed anchors delimit arguments even when the previous decoder gave no answer.
        for typ,phrases in (("domain",self.domain),("kind",self.cues)):
            for phrase in phrases:
                if phrase not in q.casefold():
                    continue
                ws=phrase.split()
                for i in range(len(ts)-len(ws)+1):
                    if [t[0] for t in ts[i:i+len(ws)]]==ws and len(ws)>boundaries.get(i,("",0))[1]:
                        boundaries[i]=(typ,len(ws))
        parts=[]
        start=0
        left="start"
        i=0
        while i<=len(ts):
            word=ts[i][0] if i<len(ts) else ""
            marker,n=boundaries.get(i,(word,1))
            if i==len(ts) or i in boundaries or not CONTENT.match(word) or word in TEMPORAL.keys()|PREPS|BREAK|FRAMING:
                if start<i:
                    parts.append((q[ts[start][1]:ts[i-1][2]],left,marker,ts[start][1],ts[i-1][2]))
                if marker not in ("«","»"):
                    left=marker
                start=i+n
                i+=n
            else:
                i+=1
        return parts

    def inspect(self,q,arm):
        parsed,domain=self.decode(q)
        if arm=="original":
            return response(parsed)
        raw=parsed["hint"] if parsed else {}
        chunks=self.chunks(q)
        ranked=[]
        alternative=re.search(r"\b(или|либо)\b",q,re.I)
        if alternative and arm!="coverage":
            left,right=q[:alternative.start()].rstrip(),q[alternative.end():].lstrip()
            phrases=self.forms|self.known
            a=max((s for s in phrases if re.search(r"(?<!\w)"+re.escape(s)+"$",left,re.I)),key=len,default="")
            b=max((s for s in phrases if re.match(re.escape(s)+r"(?!\w)",right,re.I)),key=len,default="")
            span=q[len(left)-len(a):len(q)-len(right)+len(b)].strip()
            return response(parsed,span,"ambiguous","explicit alternative")
        for form in self.forms:
            if not acquisition.contains(q,form):
                continue
            meanings=self.ledger.senses(form,domain)
            if len(meanings)!=1:
                kind="ambiguous" if len(meanings)>1 else "entity"
                pos=q.casefold().find(form)
                ranked.append((12,pos,q[pos:pos+len(form)],kind,"multiple senses" if len(meanings)>1 else "no confirmed sense in domain"))
        for phrase,left,right,start,end in chunks:
            key=phrase.casefold()
            words=key.split()
            typ="context" if left in TEMPORAL else "entity"
            if (len(words)>5 or self.ledger.senses(key,domain) or self.lexical(key)
                or key in self.ctx_known):
                continue
            unknown=sum(w not in self.words for w in words)
            if arm=="coverage":
                if unknown:
                    ranked.append((unknown/len(words),start,phrase,typ,"uncovered content"))
                continue
            attached=left in GOVERNORS or left in TEMPORAL or right=="kind"
            if not attached:
                continue
            # Whole old mentions may be embedded inside an unexplained compound.
            # A grounded full quote is evidence only if its meaning is licensed.
            if not unknown and any(key==v[1].casefold() for v in raw.values()):
                continue
            without=self.decode(q[:start]+q[end:])[0]
            before=[v[0] for _,v in sorted(raw.items())]
            after=[v[0] for _,v in sorted(without["hint"].items())] if without else []
            ignored=bool(before and before==after)
            partial=any(v[1].casefold()!=key and acquisition.contains(key,v[1]) for v in raw.values())
            if not unknown and not (len(words)>1 and partial and ignored):
                continue
            score=2+int(left=="kind" or left in TEMPORAL)+int(len(words)>1)+int(ignored or not raw)
            if score>=4:
                ranked.append((score,start,phrase,typ,"unlicensed argument; deletion "+("preserves roles" if ignored else "changes or lacks roles")))
        if ranked:
            _,_,span,typ,reason=min(ranked,key=lambda x:(-x[0],x[1],-len(x[2]),x[2]))
            return response(parsed,span,typ,reason)
        return response(parsed)


def ledger_view(ledger,allowed):
    view=acquisition.Ledger()
    view.active={i:r for i,r in ledger.active.items() if i in allowed}
    view.pending=ledger.pending.copy()
    return view


def response(parsed,span=None,kind=None,reason=None):
    prompts={"ambiguous":"Какой из смыслов имеет здесь выражение",
             "entity":"Какой предмет обозначает здесь выражение",
             "context":"Какое обстоятельство обозначает здесь выражение"}
    return dict(proposal=parsed, accepted=None if span else parsed, span=span, kind=kind, reason=reason,
                question=f"{prompts[kind]} «{span}»?" if span else None)
