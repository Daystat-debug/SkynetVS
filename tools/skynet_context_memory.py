"""Synthetic host context affects interpretation, never source authority."""
from copy import deepcopy
from itertools import product
from math import prod
from time import monotonic

import skynet_episode_memory as mem


class Context:
    """Observable host selections. Switching project invalidates all local selections."""
    def __init__(self):
        self.project = None
        self.facets = {}
        self.disputed = set()

    def update(self, events):
        for event in events:
            action,*args = event
            if action=="open":
                self.project, = args
                self.facets.clear()
                self.disputed.clear()
            elif action=="set":
                key,value = args
                self.facets[key] = value
            elif action=="unset":
                self.facets.pop(args[0],None)
            elif action=="challenge":
                self.disputed.add(mem.words(args[0]))
            else:
                raise ValueError("unknown context event")


def relevant(events,project):
    return [e for e in events if e["project"]==project and e["admission"]=="scoped_convention"]


def active(records,description):
    revoked = {(i,mem.words(alias)) for e in records for i,alias in e["correct"]}
    rows = []
    for e in records:
        for alias,value in e["terms"]:
            term = mem.words(alias)
            if (e["id"],term) not in revoked and mem.dialog.choice.contains(description,term):
                rows.append((term,mem.words(value),e))
    return rows


def world(rows,facets,session,description,kind):
    terms,support,witness = {},{},[]
    for key in dict.fromkeys(k for k,_,_ in rows):
        candidates = [(v,e,frozenset(e["scope"].items())) for k,v,e in rows if k==key and
                      all(facets.get(f)==x for f,x in e["scope"].items())]
        chosen = [(v,e) for v,e,s in candidates if not any(s<t for _,_,t in candidates)]
        if not chosen:
            # A term known only under an exception has no default translation.
            return None,dict(reason="no_applicable_scope",used=[],witness=witness)
        terms[key] = {v for v,e in chosen}
        support[key] = [e["id"] for v,e in chosen if tuple(e["anchor"]) in {c[:3] for c in session.cards}]
        witness.extend(dict(id=e["id"],value=" ".join(v),scope=e["scope"]) for v,e in chosen)
    ix,log = mem.term_nomination(description,terms,support,session,session.pending,kind,{"used":[]})
    return ix,dict(log,witness=witness)


def decide(events,ctx,session,arm):
    """Each possible completion of missing facets is tested against the same live menu."""
    req = session.pending
    report = dict(mode="ask" if req else "initial",reason="ordinary_dialogue",worlds=[])
    if not req or req["axis"]!="object" or arm=="dialogue":
        return None,report
    part = session.first["parts"][req["part"]]
    kind,description = mem.subject(part["text"])
    records = relevant(events,ctx.project)
    if not kind or kind!=part["kind"]:
        return None,dict(report,reason="requirement_uncertain")
    rows = active(records,description)
    if arm=="dictionary":
        rows = [row for row in rows if not row[2]["scope"]]
    if not rows:
        return None,dict(report,reason="no_reusable_term")
    missing = {}
    for _,_,e in rows:
        if any(k in ctx.facets and ctx.facets[k]!=v for k,v in e["scope"].items()):
            continue
        for k,v in e["scope"].items():
            if k not in ctx.facets:
                missing.setdefault(k,set()).add(v)
    if arm in ("dictionary","unconditional"):
        missing = {}
    if prod(len(values)+1 for values in missing.values())>32:
        return None,dict(report,reason="context_budget")
    decisions = []
    keys = sorted(missing)
    for values in product(*[[None,*sorted(missing[k])] for k in keys]):
        assumed = dict(zip(keys,values))
        ix,log = world(rows,{**ctx.facets,**assumed},session,description,kind)
        report["worlds"].append(dict(assuming=assumed,**log))
        decisions.append(ix)
    report["other_than"] = {k:sorted(v) for k,v in missing.items()}
    known = decisions[0]
    if arm not in ("dictionary","unconditional") and any(k in ctx.disputed for k,_,_ in rows):
        return None,dict(report,reason="user_disputes_term")
    if len(set(decisions))==1 and known is not None:
        if arm=="confirm":
            return None,dict(report,reason="confirmation_policy")
        return known,dict(report,mode="apply",reason="unique_in_observed_context",selection=report["worlds"][0])
    if arm=="context" and known is not None and len(set(decisions))>1:
        return known,dict(report,mode="conditional",reason="unobserved_exception",
                          selection=report["worlds"][0])
    return None,dict(report,reason="scope_or_evidence_unresolved")


def prompt_for(session,log):
    prompt = session.public_prompt()
    if not prompt or not log["worlds"]:
        return prompt
    keys = sorted(log.get("other_than",{}))
    alternatives = sorted({r["value"] for w in log["worlds"] for r in w["witness"]})
    if keys or alternatives:
        prompt["prompt"] = ("Для пункта «"+session.first["parts"][prompt["part"]]["text"].strip()+
                            "» уточните нужное событие. " +
                            ("Не указан контекст: "+", ".join(keys)+". " if keys else "")+
                            ("Значения в опыте: "+", ".join(alternatives)+". " if alternatives else "")+
                            "Какой вариант вы имеете в виду?")
    return prompt


def apply(session,index,log):
    """Read-only memory choice consumes the sole continuation. It cannot issue a teaching event."""
    start = monotonic()
    i = session.pending["part"]
    card = session.cards[session.pending["shown"][index]]
    out,reason,steps = session.resume("#"+str(index+1))
    log.update(origin="memory",continuation="selected_host_option" if reason=="explicit_choice" else reason)
    if monotonic()-start>=mem.dialog.loop.TIME_LIMIT:
        return dict(state="failed",reason="deadline",snapshot=None,parts=[],steps=steps),None,steps
    if out["state"]=="failed" or out["snapshot"]!=session.first["snapshot"]:
        return out,None,steps
    part = out["parts"][i] if i<len(out["parts"]) else {}
    obj = part.get("object") or {}
    same = (obj.get("owner"),obj.get("path"),obj.get("line"))==card[1:]
    prior = session.first["parts"]
    retained = all(j<len(out["parts"]) and all(c in out["parts"][j]["claims"] for c in p["claims"])
                   for j,p in enumerate(prior) if p["claims"])
    if (reason!="explicit_choice" or not same or not part["direct"] or part["gap"] or
            part["kind"]!=prior[i]["kind"] or not retained):
        # resume checked the old receipts and HEAD even when the proposed locator failed.
        log["reason"]="continuation_exhausted"
        return session.first,None,steps
    if log["mode"]=="conditional":
        conditions = [f"{k} вне вариантов «{'», «'.join(v)}»" for k,v in log["other_than"].items()]
        branch = dict(part=i,label=card[0],assumption="Если "+", ".join(conditions),excludes=log["other_than"],
                      kind=part["kind"],result=deepcopy(part),origin="memory_hypothesis")
        return session.first,branch,steps
    out["interpretation"] = dict(origin="memory",label=card[0],episodes=log["selection"]["used"])
    return out,None,steps
