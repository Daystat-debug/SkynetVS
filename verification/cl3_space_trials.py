"""Compare bottom-up generation with top-down support splits and scalar evaluation."""
from functools import lru_cache
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cognitive_trials import require,save
from cl3_space import digest,inspect,record,resolve,synthesize


@lru_cache(None)
def split(mask):
    if mask.bit_count()==1:
        return {sum(2**k for k in range(64) if k&mask)}
    out = set()
    for a in range(1,mask):
        b = a^mask
        if a<b and a|mask==mask:
            for x in split(a):
                for y in split(b):
                    out.update((x&y,x|y,x^y))
    return out


def scalar(t,k,lookup):
    if isinstance(t,str):
        return scalar(lookup[t],k,lookup)
    if type(t)==int:
        return bool(k & (1<<t))
    op,a,b = t
    x,y = scalar(a,k,lookup),scalar(b,k,lookup)
    return {"&":x and y,"|":x or y,"^":x!=y}[op]


def audit(space,records):
    lookup = {r["id"]:r["tree"] for r in records}
    for v,t in space.items():
        require(v==sum(int(scalar(t,k,lookup))<<k for k in range(64)))


def main():
    levels,chains = [],[]
    for cap in range(1,5):
        space,cost = synthesize([],cap,cap)
        ref = set().union(*(split(m) for m in range(1,64) if m.bit_count()<=cap))
        require(space.keys()==ref)
        audit(space,[])
        levels.append(dict(cost=cost,keys=digest(sorted(ref)),trees=list(space.items())))
    small,_ = synthesize([],2,4)
    for value,tree in small.items():
        if type(tree)==int:
            continue
        a = record("a","fixture",tree,[])
        extended,cost = synthesize([a],2,4)
        audit(extended,[a])
        require(small.keys()<extended.keys()<=space.keys())
        b = record("b","fixture",next(t for v,t in extended.items() if v not in small),[a])
        deep,more = synthesize([a,b],2,4)
        audit(deep,[a,b])
        c = record("c","fixture",next(t for v,t in deep.items() if v not in extended),[a,b])
        require(extended.keys()<deep.keys()<=space.keys() and b["deps"]==[a["id"]] and c["deps"]==[b["id"]])
        require(inspect(c["tree"],resolve([a,b]))[1].bit_count()==4)
        chains.append(dict(records=[a,b,c],step=cost,deep=more,added=sorted(deep.keys()-small.keys())))
    bad = dict(a,value=value^1)
    bad["id"] = digest({k:v for k,v in bad.items() if k!="id"})
    refused = []
    for attempt in (lambda:resolve([b]),lambda:inspect(["^",2,2],{}),lambda:resolve([bad])):
        try:
            attempt()
        except ValueError:
            refused.append(True)
    require(len(chains)==45 and len(refused)==3)
    save("v3-1",["cl3_space.py","cl3_space_trials.py","cognitive_core.py","cognitive_trials.py",
                 "cognitive_language.py","frames.py"],dict(levels=levels,chains=chains,refused=refused,
                 summary=dict(sizes=[x["cost"]["functions"] for x in levels],chains=len(chains),
                              added=len(chains[0]["added"]),rejected=len(refused))))


if __name__=="__main__":
    main()
