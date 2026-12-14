"""Isolated synthetic duration lessons. A trusted lab harness stores the event stream."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import cognitive_language as language
from cognitive_core import digest
from cognitive_reason import solve
from skynet.knowledge import Lesson, infer


def require(ok):
    if not ok:
        raise ValueError("invalid lesson transition")


def inquire(session):
    require(set(session)=={"profile","context","text","source","consent","expires"})
    if session["consent"] is not True:
        return None
    outcome = solve(session["text"],session["context"],[],episode=session["source"])
    require(outcome["state"]=="missing" and len(outcome["remaining"][0][1])==1)
    q = outcome["question"]
    return dict(name=q["name"],prompt=q["prompt"],ticket=digest([session,q]))


def offer(session,reply):
    q = inquire(session)
    require(q and set(reply)=={"ticket","seconds","source"})
    require(reply["ticket"]==q["ticket"] and session["source"]==reply["source"])
    require(type(reply["seconds"]) is int)
    lesson = Lesson("duration",session["context"],q["name"],str(reply["seconds"]))
    require(lesson.valid())
    card = dict(kind=lesson.kind,context=lesson.context,name=lesson.name,value=lesson.value,
                source=session["source"],profile=session["profile"],expires=session["expires"])
    return dict(step="offer",session=session,reply=reply,card=card,id=digest([session,reply,card]))


def replay(events):
    offered,consumed,active,retired,sources = {},set(),{},set(),set()
    for e in events:
        uid = e["id"]
        step = e["step"]
        if step=="offer":
            require(e==offer(e["session"],e["reply"]))
            source = e["card"]["source"]
            require(source not in sources and uid not in retired)
            sources.add(source)
            offered[uid] = e["card"]
        elif step=="decide":
            require(set(e)=={"step","id","source","accept","when","fingerprint"})
            require(uid in offered and uid not in consumed and type(e["accept"]) is bool)
            card = offered[uid]
            require(e["fingerprint"]==digest(card) and e["source"]==card["source"])
            require(type(e["when"]) is int and 0<=e["when"]<card["expires"])
            consumed.add(uid)
            if e["accept"]:
                active[uid] = dict(card,id=uid,since=e["when"])
        elif step=="revoke":
            require(set(e)=={"step","id"} and uid in active)
            del active[uid]
            retired.add(uid)
        elif step=="erased":
            require(set(e)=={"step","id"} and uid not in offered)
            retired.add(uid)
        else:
            raise ValueError("unknown step")
    return active,retired


def erase(events,uid):
    active,_ = replay(events)
    require(uid in active)
    return [e for e in events if e["id"]!=uid]+[dict(step="erased",id=uid)]


def restore(current,backup):
    """Only whole, previously confirmed pairs may fill gaps. Local tombstones dominate."""
    _,retired = replay(current)
    prior,_ = replay(backup)
    present = {e["id"] for e in current}
    result = current+[e for e in backup if e["id"] in prior and e["id"] not in retired|present]
    replay(result)
    return result


def view(active,profile,now):
    return [r for r in active.values() if r["profile"]==profile and r["since"]<=now<r["expires"]]


def static(text,ctx,facts,exact):
    """Stateless table re-created per question. Independent evaluation on the same parse."""
    row = language.read(text)
    if row["selected"] is None:
        return None
    repeat,terms,limit = row["candidates"][0]["tree"]
    if exact:
        if repeat!=1 or len(terms)!=1 or terms[0][1]!=1 or limit is not None:
            return None
        match = infer(facts,"duration",ctx,terms[0][0])
        return int(match.value) if match.state=="unique" else None
    table = {}
    for r in facts:
        if r["kind"]=="duration" and r["context"]==ctx:
            table.setdefault(r["name"],set()).add(int(r["value"]))
    running = 0
    for name,n in terms:
        values = table.get(name,set())
        if len(values)!=1:
            return None
        running += n*next(iter(values))
    seconds = running*repeat
    return seconds if limit is None else seconds<=limit


def evidence(result):
    fields = ("state","answer","gap","proof")
    return {k:result[k] for k in fields if k in result}


def compare(data):
    events,tests,base = data["journal"],data["tests"],data["base"]
    active,_ = replay(events)
    # The static paths receive the same confirmed card contents, including source IDs.
    observations = []
    for case in tests:
        ctx = case["context"]
        facts = base+view(active,case["profile"],case["now"])
        results = []
        for text in case["tasks"]:
            results.append(dict(memory=evidence(solve(text,ctx,facts)),
                                disabled=evidence(solve(text,ctx,base)),
                                exact=static(text,ctx,facts,True),static=static(text,ctx,facts,False)))
        observations.append(dict(facts=digest(facts),results=results))
    return observations


def retention(data):
    """At every prefix re-read every earlier fact via the language interface."""
    events,base,tests = data["journal"],data["base"],data["tests"]
    observations = []
    for i,case in enumerate(tests):
        active,_ = replay(events[:2*(i+1)])
        facts = base+view(active,case["profile"],case["now"])
        observations.append([solve(t["tasks"][2],t["context"],facts)["answer"] for t in tests[:i+1]])
    return observations


def dispatch(msg):
    op = msg["op"]
    if op=="ask":
        return inquire(msg["session"])
    if op=="offer":
        return offer(msg["session"],msg["reply"])
    if op=="validate":
        try:
            active,_ = replay(msg["journal"])
        except (KeyError,ValueError,TypeError):
            return "invalid"
        return len(active)
    if op=="retention":
        return retention(msg)
    if op=="restore":
        stream = msg["journal"]
        if msg["erase"]:
            for uid in msg["erase"]:
                stream = erase(stream,uid)
        return restore(stream,msg["backup"])
    if op=="compare":
        return compare(msg)
    raise ValueError("unknown operation")


if __name__=="__main__":
    language.serve(dispatch)
