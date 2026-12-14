"""Ground questions using scoped, confirmed facts. Never disambiguate by lookup failure."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import cognitive_language as language
from cognitive_core import ask, candidate, cite, digest, learned, rule
from skynet.knowledge import infer


def prompt(ticket,kind,text,**slots):
    session = dict(episode=ticket,cost=0,history=[])
    return ask(session,kind,text,**slots)["request"]


def split(text,choices,ticket):
    """Minimize the largest surviving partition. Do not rank unknown answers."""
    probes = []
    for i,term in enumerate(choices[0]["terms"]):
        values = [c["terms"][i]["name"] for c in choices]
        probes.append(("sense",i,values,term["noun"]))
    probes.append(("scope",-1,["всё" if c["tree"][0]==2 else "первое" for c in choices],
                   choices[0]["head"]))
    scored = [(max(values.count(v) for v in set(values)),k,kind,i,values,span)
              for k,(kind,i,values,span) in enumerate(probes) if len(set(values))>1]
    if not scored:
        raise ValueError("unseparated readings")
    _,_,kind,i,values,span = min(scored)
    groups = {v:[j for j,t in enumerate(values) if t==v] for v in sorted(set(values))}
    focus = text[slice(*span[1:])]
    if kind=="sense":
        lemma = choices[0]["terms"][i]["lemma"]
        labels = {v:f"{lemma} {k} ({v})" for k,v in language.SENSES[lemma].items()}
        question = f"Что означает «{focus}» в позиции {i+1}: "+" или ".join(labels[g] for g in groups)+"?"
    else:
        question = "Повторить первое занятие или всё перечисленное?"
    return prompt(ticket,kind,question,index=i,groups=groups)


def build_proof(text,c,context,facts):
    """Build the arithmetic obligation and retain all supporting record IDs."""
    factor,terms,limit = c["tree"]
    grounds = [cite(text,*c["head"][1:]),rule("sum sequential durations in seconds")]
    for span in (c["repeat"],c["limit"]):
        if span:
            grounds.append(cite(text,*span[1:]))
    steps = []
    for (name,n),term in zip(terms,c["terms"],strict=True):
        ev = infer(facts,"duration",context,name)
        if ev.state!="unique":
            return None,dict(state=ev.state,name=name,ids=list(ev.ids))
        grounds.append(cite(text,*term["span"][1:]))
        grounds.extend(learned(uid,ev.value) for uid in ev.ids)
        steps.append(dict(name=name,count=n,seconds=int(ev.value),ids=list(ev.ids)))
    total = factor*sum(s["seconds"]*s["count"] for s in steps)
    proof = candidate(dict(factor=factor,steps=steps,total=total,limit=limit),text,grounds)
    return proof,None


def verify(proof,context,facts,tree):
    """Read the scoped rows afresh. Extra, withdrawn or altered support invalidates the proof."""
    ob = proof["obligation"]
    if ob["context"]!=context:
        return False
    for constraint in ob["bindings"]:
        relevant = [r for r in facts if (r["kind"],r["context"],r["name"])==
                    ("meaning",context,constraint["lemma"])]
        if (sorted(r["id"] for r in relevant)!=constraint["ids"] or
                any(r["value"]!=constraint["sense"] for r in relevant)):
            return False
    for g in proof["grounds"]:
        if g["from_"]=="lesson" and not any(r["id"]==g["event"] and r["value"]==g["quote"]
                                               and r["context"]==context for r in facts):
            return False
        if g["from_"]=="question" and proof["wording"][slice(*g["span"])]!=g["quote"]:
            return False
    if [ob["factor"],[[s["name"],s["count"]] for s in ob["steps"]],ob["limit"]]!=tree:
        return False
    total = 0
    for s in ob["steps"]:
        rows = [r for r in facts if (r["kind"],r["context"],r["name"])==("duration",context,s["name"])]
        if (not rows or sorted(r["id"] for r in rows)!=s["ids"]
                or any(r["value"]!=str(s["seconds"]) for r in rows)):
            return False
        total += s["count"]*int(rows[0]["value"])
    return total*ob["factor"]==ob["total"]


def solve(text,context,facts,*,greedy=False,clarification=None,episode="lab"):
    parsed = language.read(text)
    options = parsed["candidates"]
    ticket = digest([episode,text,context,facts,clarification])
    row = dict(state="unsupported",answer=None,context=context,support=[],readings=options)
    bindings = []
    if not options:
        return row
    if greedy:
        options = options[:1]
    else:
        for i,term in enumerate(options[0]["terms"]):
            if len({c["terms"][i]["name"] for c in options})==1:
                continue
            ledger = [r for r in facts if (r["kind"],r["context"],r["name"])==("meaning",context,term["lemma"])]
            if not ledger:
                continue
            row["support"].extend(r["id"] for r in ledger)
            senses = {r["value"] for r in ledger}
            options = [c for c in options if c["terms"][i]["name"] in senses]
            if len(senses)!=1 or not options:
                return dict(row,state="conflict",question=prompt(ticket,"review",
                    f"Какую привязку «{term['lemma']}» пересмотреть?",ids=row["support"]))
            bindings.append(dict(lemma=term["lemma"],sense=ledger[0]["value"],
                                 ids=sorted(r["id"] for r in ledger)))
    if clarification:
        q,answer = clarification
        row["clarification"] = dict(question=q,reply=cite(answer,0,len(answer),"clarification"))
        if q["kind"]=="count":
            n = language.lexical.quantity(answer)
            if not n or n>4:
                return dict(row,state="invalid_reply")
            options = deepcopy(options)
            for c in options:
                c["tree"][1][q["index"]][1] = n
                c["terms"][q["index"]]["count"] = n
        elif q["kind"] in {"sense","scope"} and answer in q["groups"]:
            options = [options[k] for k in q["groups"][answer]]
        else:
            return dict(row,state="invalid_reply")
    row["remaining"] = [c["tree"] for c in options]
    if len(options)>1:
        return dict(row,state="ambiguous",question=split(text,options,ticket))
    c = options[0]
    for i,(name,n) in enumerate(c["tree"][1]):
        if n is None:
            return dict(row,state="missing_count",question=prompt(ticket,"count",
                f"Сколько повторов занятия «{name}» учитывать (1–4)?",index=i))
    proof,gap = build_proof(text,c,context,facts)
    if gap:
        name = gap["name"]
        if gap["state"]=="missing":
            return dict(row,state="missing",gap=gap,question=prompt(ticket,"duration",
                f"Сколько секунд занимает «{name}» {'дома' if context=='home' else 'на работе'}?",name=name))
        return dict(row,state="conflict",gap=gap,question=prompt(ticket,"review",
                    f"Какие сведения о длительности «{name}» пересмотреть?",ids=gap["ids"]))
    proof["obligation"].update(context=context,bindings=bindings)
    proof["grounds"].extend(learned(uid,b["sense"]) for b in bindings for uid in b["ids"])
    if not verify(proof,context,facts,c["tree"]):
        raise ValueError("unverified conclusion")
    ob = proof["obligation"]
    answer = ob["total"] if ob["limit"] is None else ob["total"]<=ob["limit"]
    return dict(row,state="answer",proof=proof,answer=answer)


class Turn:
    def __init__(self,text,context,facts,episode):
        self.text,self.episode = text,episode
        self.first = solve(text,context,facts,episode=episode)
        self.used = False

    def reply(self,ticket,value,context,facts):
        if self.used:
            return dict(state="consumed")
        self.used = True
        fresh = solve(self.text,context,facts,episode=self.episode)
        q = fresh.get("question")
        if not q or fresh!=self.first or ticket!=q["ticket"]:
            return dict(state="stale")
        return solve(self.text,context,facts,clarification=(q,value),episode=self.episode)


def dialogue(item):
    text,ctx,facts = item["text"],item["context"],item["facts"]
    turn = Turn(text,ctx,facts,item["episode"])
    first = turn.first
    row = dict(first=first,greedy=solve(text,ctx,facts,greedy=True))
    if "reply" in item:
        token = first["question"]["ticket"]
        other = "work" if ctx=="home" else "home"
        row["final"] = turn.reply(token,item["reply"],ctx,facts)
        row["replay"] = turn.reply(token,item["reply"],ctx,facts)["state"]
        row["changed"] = Turn(text,ctx,facts,item["episode"]).reply(token,item["reply"],other,facts)["state"]
        row["substitution"] = Turn(text,ctx,facts,item["episode"]).reply("bad",item["reply"],ctx,facts)["state"]
    if "proof" in first:
        tree = first["remaining"][0]
        changed = deepcopy(first["proof"])
        changed["obligation"]["total"] += 1
        row["tamper"] = verify(changed,ctx,facts,tree)
        row["withdrawn"] = verify(first["proof"],ctx,[],tree)
        if first["support"]:
            reduced = [r for r in facts if r["id"] not in first["support"]]
            row["lost_sense"] = verify(first["proof"],ctx,reduced,tree)
    return row


if __name__=="__main__":
    language.serve(dialogue)
