"""Teacher-side interface and static controls. No table crosses into the learner."""
from itertools import combinations
from pathlib import Path
from random import Random
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cognitive_trials import batch,require
from cl2_relation import POLICIES,example,signature

WORKER = "cl2_relation.py"
TEST = (0,7,14,18,29,33,40,47)
POOL = sorted(set(range(48))-set(TEST))


def truth(rule,k):
    for test in rule.split("&"):
        i = int(test[0])
        if i==4:
            value = "<=>"[k%3]
        else:
            value = "!" if k//3 & (1<<i) else "="
        if (value==test[-1])!=("!" not in test):
            return False
    return True


def tables():
    atoms = [f"{i}{op}" for i in range(4) for op in ("=","!=")]
    atoms += [f"4{neg}{op}" for neg in ("","!") for op in "<=>"]
    rules = atoms+[a+"&"+b for a,b in combinations(atoms,2) if a[0]!=b[0]]
    return {r:tuple(truth(r,k) for k in range(48)) for r in rules}


TABLE = tables()


def lessons():
    order = POOL.copy()
    Random(211).shuffle(order)
    ids = Random(213)
    for r,values in TABLE.items():
        seeds = [next(k for k in order if values[k]==y) for y in (True,False)]
        yield r,dict(episode=f"t{ids.getrandbits(64):016x}",context="соседство",teacher="lab",
                     seeds=seeds,labels=[values[k] for k in POOL],consent=True)


def train(course):
    requests,lookup = [],[]
    for task in course:
        labels = dict(zip(POOL,task["labels"],strict=True))
        for policy in POLICIES:
            origin = {k:task[k] for k in ("episode","context","teacher")}
            origin.update(limit=5,pool=POOL,policy=policy,seeds=[[k,labels[k]] for k in task["seeds"]])
            requests.append(dict(origin=origin))
            lookup.append((labels,task["consent"]))
    sessions = batch(WORKER,requests)
    for _ in range(5):
        pending,indices = [],[]
        for i,s in enumerate(sessions):
            view = s["saved"]["current"]
            if "question" in view:
                q = view["question"]
                require(signature(q["pair"])==q["code"])
                pending.append(dict(**s,ticket=q["ticket"],reply=lookup[i][0][q["code"]],
                                    context=s["saved"]["origin"]["context"]))
                indices.append(i)
        if not pending:
            break
        for i,s in zip(indices,batch(WORKER,pending),strict=True):
            sessions[i] = s
    for s,(labels,consent) in zip(sessions,lookup,strict=True):
        view = s["saved"]["current"]
        require("question" not in view)
        # Consent covers exactly this proposal. No extra membership or correction signal.
        if view["state"]=="offer" and consent:
            s.update(approval=dict(teacher=s["saved"]["origin"]["teacher"],
                                   proposal=view["proposal"],consent=True))
    return sessions


def predict(sessions,pairs):
    return batch(WORKER,[dict(s,pairs=pairs[s["saved"]["origin"]["episode"]]) for s in sessions])


def static(s,pairs):
    state = s["saved"]
    rows = state["origin"]["seeds"]+[[e["before"]["question"]["code"],e["reply"]]
                                   for e in state["history"]]
    compatible = [r for r,t in TABLE.items() if all(t[k]==y for k,y in rows)]
    approved = s.get("approval")
    r = compatible[0] if len(compatible)==1 and approved and len(set(dict(rows).values()))==2 else None
    codes = [signature(pair) for pair in pairs]
    return dict(live=sorted(compatible),rule=r,exhaustive=[TABLE[r][k] if r else None for k in codes],
                composition=[truth(state["current"]["rule"],k) if approved else None for k in codes],
                exact=[dict(rows).get(k) for k in codes])
