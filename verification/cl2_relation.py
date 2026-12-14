"""Finite version space. Pure worker, unaware of the teacher's table and review set."""
from functools import lru_cache
from itertools import combinations,product
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import cognitive_language as language
from cognitive_core import digest
from cl2_session import run

AXES = [[str(i)+op for op in ("=","!=")] for i in range(4)]
AXES.append(["4"+op for op in ("<","=",">","!<","!=","!>")])
RULES = [a for axis in AXES for a in axis]+[
    a+"&"+b for x,y in combinations(AXES,2) for a,b in product(x,y)]
POLICIES = ("fixed","batch","adaptive")


def holds(rule,pair):
    left,right = pair
    for atom in rule.split("&"):
        i = int(atom[0])
        op = "<" if left[i]<right[i] else ">" if left[i]>right[i] else "="
        if (atom[-1]==op)==("!" in atom):
            return False
    return True


def example(code,base=0):
    left = [base]*4
    right = [(base+((code//3>>i)&1))%3 for i in range(4)]
    a,b = [(0,2),(base,base),(2,0)][code%3]
    return [left+[a],right+[b]]


def signature(pair):
    a,b = pair
    mask = sum((a[i]!=b[i])<<i for i in range(4))
    return 3*mask+1+(a[4]>b[4])-(a[4]<b[4])


YES = [frozenset(r for r in RULES if holds(r,example(k))) for k in range(48)]


def partition(group,k):
    return group-YES[k],group & YES[k]


@lru_cache(maxsize=512)
def plan(rules,pool):
    groups = [frozenset(rules)]
    order = []
    while len(order)<len(pool):
        def gain(k):
            return sum(len(a)*len(b) for a,b in (partition(g,k) for g in groups))
        k = max((x for x in pool if x not in order),key=gain)
        order.append(k)
        groups = [p for g in groups for p in partition(g,k) if p]
        if len(groups)==len(rules):
            order.extend(x for x in pool if x not in order)
            break
    return order


def observations(o,h):
    return o["seeds"]+[[t["before"]["question"]["code"],t["reply"]] for t in h]


def assess(o,h):
    seen = observations(o,h)
    if any(type(y)!=bool for k,y in seen):
        return dict(state="invalid_reply")
    live = frozenset(RULES)
    initial = live
    for i,(k,y) in enumerate(seen):
        live = partition(live,k)[y]
        if i<len(o["seeds"]):
            initial = live
    row = dict(live=sorted(live))
    if not live:
        return dict(row,state="conflict")
    if len(live)==1 and len({y for k,y in seen})==2:
        rule, = live
        return dict(row,state="offer",rule=rule,proposal=digest([o,h,rule]))
    used = {k for k,y in seen}
    pool = tuple(sorted(o["pool"]))
    candidates = [k for k in pool if k not in used]
    state = "ambiguous" if seen else "missing"
    if not candidates or not any(all(partition(live,k)) for k in candidates):
        return dict(row,state=state)
    policy = o["policy"]
    if policy=="adaptive":
        k = min(candidates,key=lambda x:max(map(len,partition(live,x))))
    elif policy in ("fixed","batch"):
        order = plan(tuple(RULES) if policy=="fixed" else tuple(sorted(initial)),pool)
        k = next(x for x in order if x in candidates)
    else:
        raise ValueError("policy")
    pair = example(k)
    no,yes = partition(live,k)
    q = dict(kind="relation",code=k,pair=pair,no=len(no),yes=len(yes),strategy=policy,
             prompt=f"Верно ли отношение «{o['context']}» для пары {pair[0]} и {pair[1]} в этом порядке?")
    return dict(row,state=state,question=q)


def confirmed(item):
    s = item["saved"]
    o,h,c = s["origin"],s["history"],s["current"]
    if digest(s)!=item["pin"] or c.get("state")!="offer" or item.get("approval")!=dict(
            teacher=o["teacher"],proposal=c["proposal"],consent=True):
        return None
    if item["approval"]["consent"] is not True:
        return None
    fresh = run(dict(origin=o),assess)
    for event in h:
        if fresh["saved"]["current"]!=event["before"] or "question" not in event["before"]:
            return None
        fresh = run(dict(**fresh,context=o["context"],ticket=event["before"]["question"]["ticket"],
                         reply=event["reply"]),assess)
    return c["rule"] if fresh["pin"]==item["pin"] else None


def dispatch(item):
    if "pairs" in item:
        rule = confirmed(item)
        return dict(rule=rule,answers=[holds(rule,p) if rule else None for p in item["pairs"]])
    return run(item,assess)


if __name__=="__main__":
    language.serve(dispatch)
