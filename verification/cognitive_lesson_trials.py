"""An external simulated teacher and arithmetic oracle. Only public, invented profiles."""
from copy import deepcopy
import json
from pathlib import Path
import random
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cognitive_core import digest
from cognitive_trials import HERE, batch, require, save

PROFILE = "synthetic"
PATHS = ("disabled","exact","static","memory")
BASE = [dict(kind="duration",id="prior-"+ctx,context=ctx,name="сушка",value=str(n))
        for ctx,n in (("home",120),("work",90))]


def process(messages):
    return batch("cognitive_lessons.py",messages)


def teach(bank,alternate,independent_source=False):
    sessions = [dict(text="Сколько длится "+c["name"]+"?",source=c["source"]+("-alt" if independent_source else ""),
                     profile=PROFILE,context=c["context"],consent=True,expires=100) for c in bank]
    questions = process([dict(op="ask",session=s) for s in sessions])
    replies = []
    for c,s,q in zip(bank,sessions,questions,strict=True):
        require(q["name"]==c["name"] and c["name"] in q["prompt"])
        replies.append(dict(source=s["source"],ticket=q["ticket"],
                            seconds=c["alternative" if alternate else "seconds"]))
    proposals = process([dict(op="offer",session=s,reply=r) for s,r in zip(sessions,replies,strict=True)])
    events = []
    for c,s,r,p in zip(bank,sessions,replies,proposals,strict=True):
        card = p["card"]
        require(card==dict(context=s["context"],profile=PROFILE,source=s["source"],expires=100,
                           kind="duration",name=c["name"],value=str(r["seconds"])))
        decision = dict(step="decide",id=p["id"],source=s["source"],when=10,
                        fingerprint=digest(card),accept=True)
        events.extend([p,decision])
    return questions,events


def test(c,i):
    plural,noun = c["plural"],c["name"]
    quantity = [f"три {plural} и две сушки",f"две {plural} и сушка",
                f"четыре {plural} и сушка",f"две сушки и три {plural}"][i%4]
    threshold = (f"Уложатся ли две {plural} и сушка в 10 минут?" if i%2==0 else
                 f"Уложится ли дважды (сушка и {noun}) в 10 минут?")
    tasks = ["Сколько займут "+quantity+"?",threshold,"Сколько длится "+noun+"?","Время сушки"]
    return dict(tasks=tasks,context=c["context"],profile=PROFILE,now=20)


def expected(c,i,key):
    n = c[key]
    prior = {"home":120,"work":90}[c["context"]]
    total = [3*n+2*prior,2*n+prior,4*n+prior,2*prior+3*n][i%4]
    return [total,2*n+(1+i%2)*prior<=600,n,prior]


def comparisons(ledger,cases):
    return dict(op="compare",journal=ledger,tests=cases,base=BASE)


def guards(events):
    tests = []
    for a,d in zip(events[::2],events[1::2],strict=True):
        forged = deepcopy(a)
        forged["card"]["value"] = "5000"
        tests.extend([[a],[a,dict(d,accept=False)],[a,dict(d,fingerprint="changed")],
                      [a,dict(d,when=100)],[a,d,d],[forged,d],[a,dict(d,source="other")]])
    results = process([dict(op="validate",journal=j) for j in tests])
    no_consent = process([dict(op="ask",session=dict(a["session"],consent=False)) for a in events[::2]])
    require(results==([0,0]+["invalid"]*5)*(len(events)//2) and all(q is None for q in no_consent))
    return dict(no_consent=no_consent,transitions=results)


def value(result,path):
    return result[path]["answer"] if path in ("disabled","memory") else result[path]


def correct(v,w):
    return type(v) is type(w) and v==w


def score(bank,streams,retained):
    # Resample lessons, not correlated tasks within a lesson.
    hits = {path:[] for path in PATHS}
    for i,c in enumerate(bank):
        gold = expected(c,i,"seconds")
        other = expected(c,i,"alternative")
        require(gold[1]!=other[1])
        factual = streams["confirmed"][i]["results"]
        for path in PATHS:
            hits[path].append(sum(correct(value(factual[j],path),gold[j]) for j in (0,1)))
            require(value(factual[3],path)==gold[3])
        require(all(value(factual[2],path)==gold[2] for path in ("exact","static","memory")))
        require(retained[i]==[x["seconds"] for x in bank[:i+1]])
        for name,rows in streams.items():
            results = rows[i]["results"]
            if name in {"confirmed","restored","conflict_removed","alternative"}:
                want = other if name=="alternative" else gold
                for j,r in enumerate(results):
                    require(correct(value(r,"memory"),want[j]))
            else:
                state = "conflict" if name=="conflict" else "missing"
                require(all(r["memory"]["state"]==state and r["memory"]["answer"] is None
                            for r in results[:3]))
                require(value(results[3],"memory")== (210-gold[3] if name=="other_context" else gold[3]))
    rng = random.Random(731)
    n = len(bank)
    intervals = {}
    for path in PATHS[:-1]:
        delta = [50*(m-x) for m,x in zip(hits["memory"],hits[path],strict=True)]
        samples = sorted(sum(rng.choices(delta,k=n))/n for _ in range(10000))
        intervals[path] = [sum(delta)/n,samples[249],samples[9749]]
    return dict(hits={k:sum(v) for k,v in hits.items()},intervals_pp=intervals,
                retained=sum(map(len,retained)),lessons=n)


def main():
    bank = json.loads((HERE/"cognitive_teacher.json").read_bytes())
    require(len(bank)==len({x["source"] for x in bank})==len({x["name"] for x in bank})==40)
    q,journal = teach(bank,False)
    alt_q,alternative = teach(bank,True)
    conflict_q,conflicting = teach(bank,True,True)
    require(q==alt_q)
    checks = guards(journal)
    cases = [test(c,i) for i,c in enumerate(bank)]
    revoke = [dict(step="revoke",id=a["id"]) for a in journal[::2]]
    remove_alt = [dict(step="revoke",id=a["id"]) for a in conflicting[::2]]
    merged,revoked,erased = process([
        dict(op="restore",journal=[],backup=journal,erase=[]),
        dict(op="restore",journal=journal+revoke,backup=journal,erase=[]),
        dict(op="restore",journal=journal,backup=journal,erase=[e["id"] for e in revoke])])
    require(merged==journal and revoked==journal+revoke and
            erased==[dict(step="erased",id=e["id"]) for e in revoke])
    # Each call uses a new interpreter. Reopen exact JSON, including after restoration.
    retained, = process([dict(comparisons(journal,cases),op="retention")])
    variants = dict(before=[],pending=journal[::2],confirmed=journal,
                    conflict=journal+conflicting,conflict_removed=journal+conflicting+remove_alt,
                    revoked=revoked,erased=erased,restored=merged)
    streams = {k:process([comparisons(events,cases)])[0] for k,events in variants.items()}
    for key,changes in (("expired",dict(now=100)),("other_profile",dict(profile="unrelated"))):
        streams[key] = process([comparisons(journal,[dict(c,**changes) for c in cases])])[0]
    opposite = [dict(c,context="work" if c["context"]=="home" else "home") for c in cases]
    streams["other_context"] = process([comparisons(journal,opposite)])[0]
    # Remove just the relevant lesson. Leave every distractor untouched.
    ablated = process([comparisons(journal+[r],[c]) for r,c in zip(revoke,cases,strict=True)])
    streams["without_one"] = [rows[0] for rows in ablated]
    changed = process([comparisons(journal[:i]+alternative[i:i+2]+journal[i+2:],[cases[i//2]])
                       for i in range(0,len(journal),2)])
    streams["alternative"] = [rows[0] for rows in changed]
    summary = score(bank,streams,retained)
    save(3,["cognitive_teacher.json","cognitive_lesson_trials.py","cognitive_lessons.py",
            "cognitive_language.py","cognitive_core.py","cognitive_reason.py","../src/skynet/knowledge.py"],
         dict(questions=q,conflict_questions=conflict_q,conflicting=conflicting,
              journal=journal,alternative=alternative,checks=checks,
              tests=cases,base=BASE,retained=retained,erased=erased,revoked=revoke,streams=streams,summary=summary))


if __name__=="__main__":
    main()
