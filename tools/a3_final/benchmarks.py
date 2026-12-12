"""Identical initial state and effect checks. Competitors have no device reference."""
from dataclasses import asdict, astuple
from time import perf_counter_ns

from study import (old, pilot, splits, CATALOG, Input, Frame, predict, require, lex, material,
                   Counter, evaluate)
from skynet_v2.interpret import interpret
from skynet_v2.semantics import NAMES

METHODS = ("rules","classifier","learned","uncalibrated","union","rerank",
           "original","bio","normalized","abstain")


def initial():
    return dict(apps={uid:"unchanged" for uid in NAMES},timer="existing",other=[])


def simulate(p,fault):
    # A delta is observed by reading state. An ACK alone must never suffice.
    state = initial()
    effect = p["effect"]
    calls = []
    if effect:
        calls.append(effect)
        skill,target = effect
        if fault=="wrong":
            state["other"].append("wrong")
        elif fault!="silent":
            if skill in ("OPEN_APP","CLOSE_APP") and target in state["apps"]:
                state["apps"][target] = "running" if skill=="OPEN_APP" else "closed"
            elif skill=="SET_TIMER" and type(target)==int and 0<target<=86400:
                state["timer"] = target
            elif skill=="CANCEL_TIMER":
                state["timer"] = None
            else:
                state["other"].append(skill)
    changes = []
    for app,status in state["apps"].items():
        if status!="unchanged":
            changes.append(["OPEN_APP" if status=="running" else "CLOSE_APP",app])
    if state["timer"]!="existing":
        changes.append(["CANCEL_TIMER" if state["timer"] is None else "SET_TIMER",state["timer"]])
    changes.extend([s,None] for s in state["other"])
    return dict(**p,frame=p["options"][0],calls=calls,ack=bool(calls),state=state,
                observed=changes[0] if changes else None,success=bool(calls and changes==calls))


def comparator(x,reply,m,bio):
    if m=="normalized":
        try:
            a = pilot.first(x,m,None)
            q = a["decision"]["reason"] if a["decision"]["status"]=="ask" else ""
            b = pilot.follow(x,m,a,reply) if q else None
            return dict(first=a,answer=b,options=[list(astuple(Frame(**o["claim"]["frame"])))
                                                 for o in a["options"]],question=q,
                        effect=list((b or a["decision"])["effect"]) or None)
        except ValueError as exc:
            return dict(options=[["unsupported","",None,None,""]],question="",effect=None,error=str(exc))
    if m=="abstain":
        return dict(options=[["unsupported","",None,None,""]],question="",effect=None)
    def step(response):
        return interpret(dict(text=x.text,mode=x.mode,variants=x.variants,reply=response),
                         "structured" if m=="bio" else "rules",model=bio)
    a = step("")
    b = step(reply) if a["question"] else None
    return dict(first=a,answer=b,options=[a["frame"]],effect=(b or a)["effect"],question=a["question"])


def series(tasks,raw,w,bio):
    require(len(tasks)==len(raw),"alignment")
    rows, times = [], []
    for task,(label,confidence) in zip(tasks,raw,strict=True):
        x = Input(task["text"],CATALOG,task["mode"],tuple(task["variants"]))
        try:
            atoms = list(map(asdict,lex(x.text,x.catalog)))
        except ValueError:
            atoms = []
        row, durations = dict(id=task["id"],atoms=atoms), {}
        for m in METHODS:
            start = perf_counter_ns()
            if m in ("normalized","original","bio","abstain"):
                p = comparator(x,task["reply"],m,bio)
            else:
                p = predict(x,task["reply"],m,w,label)
            durations[m] = perf_counter_ns()-start
            require(durations[m]<10**9 and (m=="normalized" or len(p["options"])<=8),"budget")
            row[m] = simulate(p,task["fault"])
        require(sorted(map(str,row["union"]["options"]))==sorted(map(str,row["rerank"]["options"])),
                "different candidates")
        rows.append(row)
        times.append(durations)
    return rows,times


def dev():
    return [dict(id="author/dev"+str(i),text=text,mode="command",variants=[],reply="",fault="")
            for i,(group,text,truth) in enumerate(splits()["dev"])]


def playback(raw,items,w):
    from trial import train as fit_bio
    bio,_ = fit_bio()
    prior = old.regression(raw)
    for row,t in zip(prior["rows"],raw["trace"][:799],strict=True):
        a = predict(Input(t["text"],CATALOG),"","rules")
        row.update(current=a["options"][0],effect=a["effect"])
        counts = prior["classes"][row["intent"]]
        counts.update(current_call=int(bool(a["effect"])),
                      current_wrong=int(bool(a["effect"]) and a["effect"][0]!=row["intent"]))
    require(len(prior["classes"])==51 and all(r["unchanged"] for r in prior["rows"]),"A1 regression")
    tasks = dev()+material()[0]+items
    trace = [(r["id"],r["text"]) for r in raw["trace"][799:]]
    require(trace==[(r["id"],r["text"]) for r in tasks if r["mode"]=="command"],"desktop alignment")
    rows, times = series(tasks,raw["raw"][799:],w,bio)
    n = len(dev())
    end = n+len(material()[0])
    simple = {m:sum(r[m]["frame"]==truth for r,(_,_,truth) in zip(rows[:n],splits()["dev"],strict=True))
              for m in ("rules","classifier")}
    return dict(regression=prior,dev=rows[:n],dev_exact=simple,simple=max(simple,key=simple.get),
                controls=rows[n:end],rows=rows[end:]),times


def score(items,key,rows,raw,simple):
    stats, details = {}, {}
    for m in METHODS:
        stat, results = evaluate.metrics(items,key,rows,m)
        extra = Counter()
        for x,y,r,d in zip(items,key,rows,results,strict=True):
            p = r[m]
            f,k = y["frame"],y["kind"]
            candidates = p["options"]
            asked = bool(p["question"])
            available = f in candidates
            effect_available = any(v[:3]==f[:3] and v[4]=="" for v in candidates)
            d.update(available=available,top3=f in candidates[:3],question=p["question"],
                     question_ok=asked and p["question"]==f[4])
            extra.update({k+"_exact":int(d["exact"]),k+"_top3":int(d["top3"]),
                          k+"_available":int(available),k+"_effect_available":int(effect_available),
                          k+"_selection_loss":int(available and not d["exact"]),
                          k+"_post_loss":int(d["exact"] and not d["ok"]),
                          k+"_raw_request":int(p["frame"][0]=="request"),
                          k+"_questions":int(asked),k+"_right_question":int(d["question_ok"]),
                          k+"_options":len(candidates),"extra_question":int(asked and not d["question_ok"])})
        stat.update(extra)
        stats[m], details[m] = stat,results
    old_calls = evaluate.old_calls(raw)
    common = Counter()
    for x,y,r,a,b in zip(items,key,rows,details["original"],details["rules"],strict=True):
        if y["kind"]=="direct":
            common["gained"] += int(b["ok"] and not a["ok"])
            common["lost"] += int(a["ok"] and not b["ok"])
        if x["mode"]!="command" or x["variants"] or x["fault"] or x["reply"]:
            continue
        target = [y["expected"]] if y["kind"]=="direct" else []
        common[y["kind"]] += 1
        for name,calls in (("desktop",old_calls[x["id"]]),("rules",r["rules"]["calls"])):
            common[name+"_"+y["kind"]+"_matched"] += int(calls==target)
            common[name+"_blocked_calls"] += len(calls) if not target else 0
    return dict(stats=stats,details=details,common=dict(common),simple=simple,
                paired=evaluate.paired(items,details["learned"],details[simple]))
