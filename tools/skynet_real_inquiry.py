"""Core 0.28 laboratory dispatcher. All analysis operates on the host's five Git blobs."""
from collections import Counter
from math import log
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skynet_applicable_answer as release
import skynet_context_memory as contexts
import skynet_research_experience as experience

core = experience.core
loop = core.loop
host = loop.host
BASE = "0d7aa6b27696cedaa2708e50c98bba6f16dccbf2"


def quote_search(root, question, lexical):
    """Quoted evidence candidates. Only a unique, literal location question can be complete."""
    task = host.Task(question, loop.SOURCE, timeout=loop.TIME_LIMIT)
    src = None
    exact_site = False
    def tokens(text):
        return re.findall(r"[^\W_]{2,}", text.casefold())

    def retrieve(req):
        nonlocal src, exact_site
        src, ground = loop.read_head(root)
        if set(src.raw) != host.lab.SCOPE or not ground._text(question, 600) or host.lab.cli.PY_PATH.search(question):
            return loop.packet(req, src, reason="unsupported_input")
        loop.head_current(src)
        literals = core.goals.quoted(question)
        needles = literals or core.loop.diagnostic.IDENT.findall(question)
        rows = [(p, i, line.strip()) for p in sorted(src.pages)
                for i, line in enumerate(src.snapshot.sources[p].splitlines(), 1) if line.strip()]
        query = set(tokens(question))
        documents = [Counter(tokens(line)) for _, _, line in rows]
        average = sum(sum(doc.values()) for doc in documents) / len(rows)
        df = Counter(t for doc in documents for t in doc if t in query)
        scored = []
        for (p, i, line), doc in zip(rows, documents):
            hits = sum(n in line for n in needles)
            score = hits
            if lexical:
                score = sum(log(1 + (len(rows)-df[t]+0.5)/(df[t]+0.5)) * doc[t]*2.2 /
                            (doc[t]+1.2*(0.25+0.75*sum(doc.values())/average))
                            for t in query & doc.keys()) + hits*5
            if score:
                scored.append((-score, p, i, line))
        exact_site = (len(literals)==1 and sum(literals[0] in r[2] for r in rows)==1
                      and bool(re.fullmatch(r"\s*(?:где (?:записано|записана|находится)|на какой строке)"
                                            r"\s+«[^»]+»\s*\??\s*", question, re.I)))
        observations, items = [], []
        for _, p, i, line in sorted(scored)[:1 if exact_site else 4]:
            ref = host.lab.cli.calls.cited(src, p, i, i)
            item = host.checked_item(src, ref)
            items.append(item)
            observations.append(dict(text=line, anchors=[dict(ref_id=item["ref_id"], lines=[i,i])]))
        return loop.packet(req,src,observations,items,None if items else "no_match")

    def verify(req, packet, draft, delivered):
        assessment=host.verify_snapshot(src,req,packet,draft,delivered)
        loop.head_current(src)
        return assessment

    receipt=task.run(retrieve,host.propose,verify)
    packet=receipt.get("evidence_set",{})
    refs={i["ref_id"]:i["locator"] for i in packet.get("items",[])}
    claims=[dict(text=c["text"],kind="excerpt",slot=None,refs=[refs[a["ref_id"]] for a in c["anchors"]])
            for c in receipt.get("answer_proposal",{}).get("claims",[])]
    return dict(state=("partial" if claims and not exact_site else receipt["state"]),claims=claims,
                steps=1,reason=packet.get("analysis",{}).get("reason") or receipt.get("reason"),
                snapshot=packet.get("snapshot_id"),plan="lexical" if lexical else "literal")


def conversation_output(plan, out, steps):
    claims=[dict(c,slot=i) for i,p in enumerate(out["parts"]) for c in p["claims"]]
    return dict(state=out["state"],claims=claims,reason=out.get("reason"),snapshot=out.get("snapshot"),
                steps=steps,plan="dialogue",gaps=[p.get("gap") for p in out["parts"]],
                asked=bool(out.get("clarification") or plan.prompt()),details=out)


def scoped_question(q, context, history):
    """Restricted adapter for explicit synthetic project vocabulary; no source fact is cached."""
    project, facet=context
    for term in core.goals.quoted(q):
        entries=contexts.active(contexts.relevant(history,project),contexts.mem.words(term))
        matches=[e for k,_,e in entries if k==contexts.mem.words(term)]
        if not matches:
            continue
        active=[e for e in matches if e["scope"]=={"area":facet}]
        meanings={v for e in active for _,v in e["terms"]}
        if len(meanings)==1 and q.count("«"+term+"»")==1:
            return q.replace("«"+term+"»","«"+meanings.pop()+"»"),[e["id"] for e in active]
    return q,[]


def dispatch(q):
    plain=q.strip().rstrip("?! .")
    if len(core.parts(q))!=1:
        return "dialogue"
    if loop.arguments.parse(plain) or loop.endpoints(q) or loop.OWNER_QUERY.fullmatch(plain):
        return "named"
    if loop.diagnostic.interpret(q) and core.intent(q)!="runtime":
        return "named"
    if core.goals.quoted(q) and core.intent(q) in core.KINDS:
        return "discriminate"
    if loop.host.lab.cli.auto_reader.CALLER.search(q) or loop.host.lab.cli.auto_reader.ORIGIN.search(q):
        return "named"
    return "dialogue"


def run(root, q, arm, policy, context, history):
    used=[]
    if arm=="joint":
        q,used=scoped_question(q,context,history)
    route=dispatch(q) if arm in ("joint","joint_no_memory") else arm
    plan=None
    if route in ("literal","lexical"):
        result=quote_search(root,q,route=="lexical")
    elif route in ("core25","dialogue"):
        cls=release.previous.Conversation if route=="core25" else release.Conversation
        plan=cls(root,q)
        result=conversation_output(plan,plan.answer(),plan.first_steps)
    elif route in ("sequential","discriminate","pooled"):
        pick=None
        if route=="pooled":
            out,pick=experience.investigate(root,q,route,6,policy["view"],policy["margin"])
        else:
            out=core.research(q,root,route,steps=6)
        claims=[dict(kind=f["kind"],text=" ".join(f["texts"]),slot=f["slot"],
                     refs=[out["references"][k] for k in f["refs"]]) for f in out["facts"]]
        result=dict(state=out["state"],reason=out["reason"],claims=claims,steps=len(out["actions"]),
                    snapshot=out["snapshot"],details=out,plan=route,selection=pick,
                    asked=any(g.get("question") for g in out["gaps"]),gaps=[g["reason"] for g in out["gaps"]])
    elif route in ("core16","named"):
        out=loop.investigate(q,root,discovery="joint_plan" if route=="core16" else None,
                             classifier=lambda _:False)
        claims=[]
        for j,c in enumerate(out["claims"]):
            slot=next((i for i,p in enumerate(out.get("parts",[])) if j in p["claims"]),None)
            claims.append(dict(c,slot=slot))
        result=dict(state=out["state"],reason=out.get("reason"),claims=claims,steps=len(out["steps"]),
                    snapshot=out.get("snapshot"),plan=out["plan"],details=out,
                    asked=out.get("reason")=="clarification")
    else:
        raise ValueError("unknown_arm")
    result["memory_records"]=used
    return result,plan
