"""Train an anchored context extractor. No addresses, code, base predictions or gold answers."""
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from math import tanh
from random import Random

import skynet_learned_relation as spans


def features(tokens,w):
    edges=[]
    if w.start:
        edges.append("prev="+tokens[w.start-1][:5])
    if w.end<len(tokens):
        edges.append("next="+tokens[w.end][:5])
    return spans.lexical(w.words)+tuple(edges)


def fit(rows):
    width=max(len(c["context"][1].split()) for c in rows)
    positive,negative=[],[]
    examples=defaultdict(set)
    for c in rows:
        label,quote=c["context"]
        examples[label].add(quote.casefold())
        words,windows=spans.spans(c["q"],width)
        assert sum(w.quote==quote for w in windows)==1
        for w in windows:
            if w.quote==quote:
                positive.append((features(words,w),label))
            else:
                negative.append((features(words,w),"O"))
    trainer=spans.Trainer()
    rng=Random(40)
    for _ in range(16):
        data=positive+rng.sample(negative,min(len(negative),5*len(positive)))
        rng.shuffle(data)
        for fs,y in data:
            trainer.observe(fs,y)
    return dict(width=width,weights=trainer.finish(),support={k:sorted(v) for k,v in examples.items()})


@lru_cache(maxsize=16384)
def morphology(a,b):
    if a==b:
        return 1.0
    return SequenceMatcher(None,a,b,autojunk=False).ratio()


class Extractor:
    def __init__(self,model):
        self.model=model
        self.index=defaultdict(list)
        for label,phrases in sorted(model["support"].items()):
            for phrase in phrases:
                parts=tuple(phrase.split())
                self.index[len(parts)].append((label,parts))

    def extract(self,q):
        tokens,windows=spans.spans(q,self.model["width"])
        best={}
        for w in windows:
            votes=spans.scores(self.model["weights"],features(tokens,w))
            support={}
            for label,parts in self.index[len(w.words)]:
                sims=[morphology(a,b) for a,b in zip(w.words,parts)]
                sim=(min(sims)+sum(sims)/len(sims))/2
                if sim>=0.5:
                    support[label]=max(support.get(label,0),sim)
            labels=set(support)|{k for k,s in votes.items() if k!="O" and s>votes["O"]}
            for label in sorted(labels):
                learned=tanh((votes[label]-votes["O"])/8)
                score=1.5*support.get(label,0)+0.75*learned
                if score>0 and (label not in best or score>best[label][0]):
                    best[label]=score,w.quote
        if not best:
            return dict(context=None,confidence=0)
        ranked=sorted(best,key=lambda k:(-best[k][0],k))
        label=ranked[0]
        score,quote=best[label]
        runner=best[ranked[1]][0] if len(ranked)>1 else 0
        confidence=min(1,score/2.25)*min(1,max(0,score-runner))
        return dict(context=[label,quote],confidence=round(confidence,6))
