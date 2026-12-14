"""Online induction worker. The only teacher input after two seeds is one Boolean at a time."""
from pathlib import Path
import json
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cl3_space import check,digest,inspect,language,record,resolve,synthesize

TEST = (3,12,21,26,37,42,51,60)
POOL = tuple(k for k in range(64) if k not in TEST)
PATHS = ("memory","off","static","fixed","batch","look","scratch","scratch2")


def filter_seen(space,seen,cost):
    live = list(space)
    for k,y in seen:
        check(type(k)==int and k in POOL and type(y)==bool)
        cost["tests"] += len(live)
        live = [v for v in live if bool(v>>k & 1)==y]
    return live


def rebuild(history,cost):
    """Reconstruct approved concepts without importing their trees or truth vectors."""
    bank = []
    for lesson in history:
        check(set(lesson)=={"source","name","observations","approved"})
        if lesson["approved"]:
            options,stats = synthesize(bank,2,4)
            cost["combinations"] += stats["combinations"]
            v, = filter_seen(options,lesson["observations"],cost)
            bank.append(record(lesson["name"],lesson["source"],options[v],bank))
    return bank


def planned(live,n,cost):
    groups = [live]
    order = []
    for _ in range(n):
        def gain(k):
            score = 0
            for g in groups:
                cost["splits"] += 1
                a = sum(v>>k & 1 for v in g)
                score += a*(len(g)-a)
            return score
        k = max((x for x in POOL if x not in order),key=gain)
        order.append(k)
        groups = [p for g in groups for bit in (0,1) if
                  len(p:=[v for v in g if v>>k & 1==bit])>1]
    return order


class Study:
    def __init__(self,req):
        self.mode = req["mode"]
        self.limit = req["limit"]
        check(self.mode in PATHS and self.limit in (7,12))
        self.cost = dict(combinations=0,tests=0,splits=0)
        if self.mode=="static":
            bank = rebuild(req["history"],self.cost)
        else:
            bank = req.get("records",[])
        cold = self.mode.startswith("scratch")
        check(not bank or not (cold or self.mode=="off"))
        self.options,stats = synthesize(bank,4 if cold else 2,4)
        self.bank = resolve(bank)
        self.cost["combinations"] += stats["combinations"]
        self.cost["functions"] = len(self.options)
        self.seen = list(req["seeds"])
        self.live = filter_seen(self.options,self.seen,self.cost)
        self.order = None
        self.column = {}
        if self.mode in ("fixed","batch"):
            self.order = planned(list(self.options) if self.mode=="fixed" else self.live,
                                 self.limit+2,self.cost)

    def choose(self,keys,left):
        if self.order is not None:
            return next(k for k in self.order if k in keys)
        # Each column is a bitset over the live functions after the seeds.
        if not self.column:
            for k in keys:
                self.column[k] = sum(((v>>k)&1)<<i for i,v in enumerate(self.live))
            self.active = (1<<len(self.live))-1
        def worst(group,axis):
            self.cost["splits"] += 1
            size = group.bit_count()
            yes = (group & self.column[axis]).bit_count()
            return max(yes,size-yes)
        def rank(k):
            first = worst(self.active,k)
            if self.mode not in ("look","scratch2") or left==1:
                return first,k
            yes = self.active & self.column[k]
            # An uninformative first question cannot improve a two-step partition.
            if first==len(self.live):
                return first,first,k
            second = max(min(worst(g,x) for x in keys if x!=k) for g in (yes,self.active^yes))
            return second,first,k
        return min(keys,key=rank)

    def step(self,reply=None):
        if reply is not None:
            check(type(reply)==bool)
            self.seen.append([self.pending,reply])
            self.live = filter_seen(self.live,[self.seen[-1]],self.cost)
            if self.column:
                mask = self.column[self.pending]
                self.active &= mask if reply else ~mask
        view = dict(n=len(self.live),live=digest(sorted(self.live)))
        left = self.limit+2-len(self.seen)
        used = {k for k,y in self.seen}
        keys = [k for k in POOL if k not in used]
        if len(used)!=len(self.seen) and len(set(map(tuple,self.seen)))>len(used):
            state = "conflict"
        elif not self.live:
            state = "outside"
        elif len(self.live)==1 and len({y for k,y in self.seen})==2:
            state = "offer"
            v, = self.live
            tree = self.options[v]
            _,mask,deps,size = inspect(tree,self.bank)
            view.update(tree=tree,value=v,deps=deps,local=size,expanded=mask.bit_count())
        elif not left:
            state = "budget"
        elif not any((v^self.live[0]) & sum(1<<k for k in keys) for v in self.live[1:]):
            state = "ambiguous"
        else:
            self.pending = k = self.choose(keys,left)
            yes = sum(v>>k & 1 for v in self.live)
            view.update(k=k,pair=[0,k],yes=yes,no=len(self.live)-yes,
                        question=f"Связаны ли плитки 0 и {k}?")
            return view
        return dict(view,state=state,cost=self.cost.copy())


def replay(req,answers):
    study = Study(req)
    v = study.step()
    history = []
    for y in answers:
        check("k" in v)
        history.append(dict(v,reply=y))
        v = study.step(y)
    check("state" in v)
    return history,v


def serve():
    sys.addaudithook(language.lexical.seal)
    study = None
    for line in sys.stdin.buffer:
        x = json.loads(line)
        if "timing" in x:
            t = time.perf_counter_ns()
            for req,answers in x["timing"]:
                replay(req,answers)
            result = time.perf_counter_ns()-t
        elif "reply" in x:
            result = study.step(x["reply"])
        else:
            study = Study(x)
            result = study.step()
        sys.stdout.buffer.write(json.dumps(result,ensure_ascii=False).encode()+b"\n")
        sys.stdout.buffer.flush()


if __name__=="__main__":
    serve()
