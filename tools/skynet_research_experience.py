"""A read-only policy view. Stored research may nominate an ordering, never a source fact."""
from collections import defaultdict
from hashlib import sha256
from itertools import combinations
import json

import skynet_hypothesis_lab as core

SEQ,DISC="sequential","discriminate"


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def candidate_key(option):
    c,key,_,_=option
    return [c.number,core.address(c.effect),c.record["statement"]["edges"],list(key)]


def descriptor(option):
    c,key,_,cost=option
    return f"{key[0]}/{min(2,len(c.path))}/{cost}"


def features(inquiry,options,left,right):
    return dict(budget=inquiry.s.budget,remaining=inquiry.s.budget-len(inquiry.s.trace),
                requirements="+".join(sorted(set(str(s["kind"]) for s in inquiry.specs))),
                multiple=len(inquiry.specs)>1,rivals=min(4,len(options)),resolved=bool(inquiry.closed),
                cached_proof=bool(inquiry.proofs),contrast=any(inquiry.contrast(o[0].effect.fn) for o in options),
                sequential=descriptor(left),discriminate=descriptor(right),
                same_obligation=left[0].number==right[0].number)


def conditions(state):
    items=tuple(sorted(state.items()))
    return [(p,) for p in items]+list(combinations(items,2))


def fit(episodes):
    """Pair counterfactual continuations of the same publicly observed fork."""
    groups=defaultdict(dict)
    exact={}
    for e in episodes:
        if e["audit"]["technical"] or e["audit"]["unverified"]:
            continue
        groups[e["key"]][e["policy"]]=e
        if e["audit"]["direct"]:
            utility=e["audit"]["utility"]*8-e["steps"]
            if e["key"] not in exact or utility>exact[e["key"]]["utility"]:
                exact[e["key"]]=dict(id=e["id"],policy=e["policy"],utility=utility,actions=e["actions_hash"])
    pairs=[]
    for pair in groups.values():
        if set(pair)!={SEQ,DISC}:
            continue
        left,right=pair[SEQ],pair[DISC]
        if left["fork"] is None or left["fork"]!=right["fork"]:
            continue
        if not (left["audit"]["accepted"] or right["audit"]["accepted"]):
            continue
        delta=(right["audit"]["utility"]-left["audit"]["utility"])*8+left["steps"]-right["steps"]
        pairs.append(dict(ids=[left["id"],right["id"]],group=left["group"],state=left["fork"],delta=delta))
    buckets=defaultdict(lambda:defaultdict(list))
    for i,p in enumerate(pairs):
        for cond in conditions(p["state"]):
            buckets[cond][p["group"]].append(i)
    rules=[]
    for cond,by_program in sorted(buckets.items()):
        if len(by_program)<2:
            continue
        means=[sum(pairs[i]["delta"] for i in ids)/len(ids) for ids in by_program.values()]
        mean=sum(means)/len(means)
        if not mean or any(m*mean<0 for m in means):
            continue
        rules.append(dict(when=dict(cond),delta=mean,programs=len(means),
                          pairs=sorted(i for ids in by_program.values() for i in ids)))
    return dict(pairs=pairs,rules=rules,exact=exact)


def select(arm,state,view,key,margin):
    fallback=(SEQ,{"origin":"no_applicable_experience"})
    if arm in (SEQ,DISC):
        return arm,dict(origin="fixed")
    if arm=="manual":
        choice=DISC if state["contrast"] or state["remaining"]<=2 else SEQ
        return choice,dict(origin="hand_policy")
    if arm=="exact":
        hit=view["exact"].get(key)
        return (hit["policy"],dict(origin="exact_research",episode=hit["id"],actions_hash=hit["actions"])) if hit else fallback
    if arm=="nearest":
        distance=lambda p:sum(state[k]!=v for k,v in p["state"].items())
        pool=[p for p in view["pairs"] if p["state"]["requirements"]==state["requirements"]]
        if not pool:
            return fallback
        best=min(pool,key=distance)
        if distance(best)>4:
            return fallback
        return (DISC if best["delta"]>0 else SEQ),dict(origin="similar_pair",ids=best["ids"],distance=distance(best))
    if arm!="pooled":
        raise ValueError("invalid_policy")
    rules=[r for r in view["rules"] if abs(r["delta"])>=margin and
           all(state[k]==v for k,v in r["when"].items())]
    if not rules:
        return fallback
    best=max(rules,key=lambda r:(len(r["when"]),r["programs"],len(r["pairs"]),abs(r["delta"])))
    return (DISC if best["delta"]>0 else SEQ),dict(origin="cross_program_rule",rule=best["when"],
              pairs=best["pairs"],programs=best["programs"],delta=best["delta"])


def investigate(root,question,arm,budget,view=None,margin=1):
    log=dict(fork=None,selection=None,chosen=None,key=None,proposals=None)

    class Observer(core.Inquiry):
        def __init__(self,search,parts,policy,hints):
            super().__init__(search,parts,policy,hints)
            key=digest([search.src.commit,question,budget])
            if arm=="exact" and key in view["exact"]:
                self.policy,reason=select(arm,{},view,key,margin)
                log.update(chosen=self.policy,selection=reason,key=key)

        def alternatives(self):
            alternatives=[]
            for c in self.queue:
                if not c.pending or c.number in self.closed:
                    continue
                try:
                    test,payload=self.next_test(c)
                except core.route.control.Gap:
                    continue
                cost=int(not(test==("evaluate",) or test[0]=="calls" and test[1] in self.s.cache))
                if cost+len(self.s.trace)<=self.s.budget:
                    alternatives.append((c,test,payload,cost))
            return alternatives

        def choose(self,options):
            if log["chosen"] is not None:
                return super().choose(options)
            native=self.policy
            self.policy=SEQ
            ordinary=super().choose(options if native==SEQ else self.alternatives())
            self.policy=DISC
            other=super().choose(options if native==DISC else self.alternatives())
            self.policy=native
            if candidate_key(ordinary[1])==candidate_key(other[1]):
                # Record the historical decision metadata as seen by its own ordering.
                if native==DISC:
                    return other
                return ordinary
            state=features(self,ordinary[0],ordinary[1],other[1])
            key=digest([self.s.src.commit,question,budget])
            chosen,reason=select(arm,state,view,key,margin)
            log.update(fork=state,selection=reason,chosen=chosen,key=key,
                       proposals=[candidate_key(ordinary[1]),candidate_key(other[1])])
            self.policy=chosen
            return ordinary if chosen==SEQ else other

    out=core.research(question,root,DISC if arm==DISC else SEQ,steps=budget,controller_factory=Observer)
    log["key"]=digest([out["snapshot"],question,budget])
    if log["selection"] and log["selection"]["origin"]=="exact_research":
        log["selection"]["sequence_reproduced"]=digest(out["actions"])==log["selection"]["actions_hash"]
    return out,log
