"""Core 0.39 lab. Acquired mention lexicon and factorized supervised relation decoder."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import product
from math import tanh
from random import Random

import skynet_learned_relation as old


HEADS = ("domain","kind","entity")


def phrasebank(samples):
    entries = defaultdict(Counter)
    roles = defaultdict(Counter)
    width = 0
    for row in samples:
        kind = row["hint"]["kind"][0]
        for field,(label,quote) in row["hint"].items():
            phrase = quote.casefold()
            width = max(width,len(phrase.split()))
            head = field if field in HEADS else "entity"
            entries[phrase][head+"/"+label] += 1
            if head=="entity":
                for key in (kind+"/"+label,"*/"+label):
                    roles[key][field] += 1
    return dict(width=width, entries=dict(entries), roles=dict(roles))


@lru_cache(maxsize=32768)
def word_score(a,b):
    if a==b:
        return 1.0
    common = 0
    for x,y in zip(a,b):
        if x!=y:
            break
        common += 1
    return 2*common/(len(a)+len(b))


def context(words,span):
    left=words[max(0,span.start-3):span.start][::-1]
    right=words[span.end:span.end+3]
    return tuple(f"{side}{i}={w[:5]}" for side,ws in (("l",left),("r",right)) for i,w in enumerate(ws))


def orientation(words,span,cue,kind,label):
    side = "before" if span.end<=cue.start else "after"
    local = context(words,span)
    return (*local,*[kind+"/"+f for f in local], "side="+side,kind+"/"+side,
            "end="+span.words[-1][-2:], "start="+span.words[0][:4], "value="+label)


def sentence(words):
    return tuple(sorted({"word="+w[:5] for w in words} |
                        {"pair="+x[:4]+"/"+y[:4] for x,y in zip(words,words[1:])}))


def train(samples,bank):
    """Learn concepts on mention windows, predicate cues and question type separately."""
    positive = {h:[] for h in HEADS}
    negative = {h:[] for h in HEADS}
    relations,roles=[],[]
    for row in samples:
        hint = row["hint"]
        words,windows = old.spans(row["q"],bank["width"])
        mentions = {quote:(field,label) for field,(label,quote) in hint.items()}
        cue = next(w for w in windows if w.quote==hint["kind"][1])
        kind = hint["kind"][0]
        relations.append((sentence(words),kind))
        for w in windows:
            field,label = mentions.get(w.quote,("",None))
            actual = "entity" if field in ("source","target") else field
            features = old.lexical(w.words)
            for head in HEADS:
                item = features+context(words,w) if head=="kind" else features
                if head==actual:
                    positive[head].append((item,label))
                else:
                    negative[head].append((item,"O"))
            if actual=="entity":
                roles.append((orientation(words,w,cue,kind,label),field))
    rng = Random(39)
    trainers = {h:old.Trainer() for h in (*HEADS,"question","orientation")}
    for _ in range(10):
        for head in HEADS:
            epoch = positive[head]+rng.sample(negative[head],min(len(negative[head]),3*len(positive[head])))
            rng.shuffle(epoch)
            for xs,y in epoch:
                trainers[head].observe(xs,y)
        for head,data in (("question",relations),("orientation",roles)):
            rng.shuffle(data)
            for xs,y in data:
                trainers[head].observe(xs,y)
    return {h:t.finish() for h,t in trainers.items()}


def disjoint(a,b):
    return a.end<=b.start or b.end<=a.start


class Decoder:
    def __init__(self,bank,weights=None):
        self.bank,self.weights=bank,weights
        self.index=defaultdict(list)
        for phrase,counts in sorted(bank["entries"].items()):
            ws=tuple(phrase.split())
            self.index[len(ws),ws[0][:2]].append((ws,counts))

    def candidates(self,words,windows):
        options={h:[] for h in HEADS}
        for w in windows:
            lex={}
            for ws,counts in self.index[len(w.words),w.words[0][:2]]:
                matches=[word_score(a,b) for a,b in zip(w.words,ws)]
                if min(matches)<0.56:
                    continue
                sim=sum(matches)/len(matches)
                for tag,n in counts.items():
                    value=sim*n/sum(counts.values())
                    lex[tag]=max(lex.get(tag,0),value)
            for head in HEADS:
                labels={tag.split("/")[1]:v for tag,v in lex.items() if tag.startswith(head+"/")}
                learned=Counter()
                if self.weights:
                    features=old.lexical(w.words)
                    if head=="kind":
                        features+=context(words,w)
                    learned=old.scores(self.weights[head],features)
                    for tag,v in learned.items():
                        if tag!="O" and v-learned["O"]>=3:
                            labels.setdefault(tag,0)
                for label,match in labels.items():
                    gap=learned[label]-learned["O"]
                    strength=1.6*match+(0.8*tanh(gap/6) if self.weights else 0)
                    if strength>=0.60:
                        options[head].append((strength,label,w))
        # Keep distinct locations, including a possible second use of the same term.
        for h,vs in options.items():
            vs.sort(key=lambda t:(-t[0],t[1],t[2].start,t[2].end))
            options[h]=vs[:(12 if h=="entity" else 4)]
        return options

    def role_score(self,words,w,cue,kind,label):
        table=self.bank["roles"]
        def balance(key):
            row=table.get(key,{})
            return (row.get("source",0)-row.get("target",0))/(sum(row.values())+2)
        prior=0.25*balance("*/"+label)+0.4*balance(kind+"/"+label)
        if self.weights is None:
            return prior
        v=old.scores(self.weights["orientation"],orientation(words,w,cue,kind,label))
        return 0.35*prior+0.9*tanh((v["source"]-v["target"])/4)

    def decode(self,q):
        words,windows=old.spans(q,self.bank["width"])
        opts=self.candidates(words,windows)
        qs=old.scores(self.weights["question"],sentence(words)) if self.weights else Counter()
        best={}
        for kv,kind,cue in opts["kind"]:
            ends=[(v,label,w,self.role_score(words,w,cue,kind,label))
                  for v,label,w in opts["entity"] if disjoint(cue,w)]
            for a,b in product(ends,repeat=2):
                sv,src,left,ls=a
                tv,dst,right,rs=b
                if not disjoint(left,right) or src==dst=="unknown":
                    continue
                for dv,domain,ds in opts["domain"]:
                    if not all(disjoint(ds,s) for s in (cue,left,right)):
                        continue
                    score=dv+kv+sv+tv+ls-rs+0.7*tanh(qs[kind]/6)
                    key=domain,kind,src,dst
                    if key not in best or score>best[key][0]:
                        best[key]=score,(ds.quote,cue.quote,left.quote,right.quote)
        ranked=sorted(best,key=lambda k:(-best[k][0],k))
        if not ranked:
            return None,0
        key=ranked[0]
        hint={f:[label,quote] for f,label,quote in zip(old.FIELDS,key,best[key][1])}
        gap=best[key][0]-best[ranked[1]][0] if len(ranked)>1 else 100
        return hint,gap
