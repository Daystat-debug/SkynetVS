"""Oracle-only experiment: give an unordered bag of freshly checked local relations to an assembler."""
import json
from collections import defaultdict,deque

import skynet_relation_inquiry as lab


def assemble(q,rows):
    # Join exact frame/position/expression vertices. Sharing a spelling or line is insufficient.
    incident=defaultdict(set)
    for i,e in enumerate(rows):
        for v in (e["source"],e["target"]):
            incident[(e["snapshot"],tuple(v))].add(i)
    pending=set(range(len(rows)))
    groups=[]
    while pending:
        todo=deque([min(pending)]); group=set()
        while todo:
            i=todo.popleft()
            if i not in pending:
                continue
            pending.remove(i);group.add(i)
            for v in (rows[i]["source"],rows[i]["target"]):
                todo.extend(sorted(incident[(rows[i]["snapshot"],tuple(v))]&pending))
        groups.append(sorted(group))
    terms=lab.query_words(q)
    ranked=sorted(((len(terms & lab.words(" ".join(rows[i]["expression"]+" "+rows[i]["owner"] for i in g))),g)
                   for g in groups),reverse=True)
    if not ranked or not ranked[0][0] or len(ranked)>1 and ranked[0][0]==ranked[1][0]:
        return []
    return [rows[i] for i in ranked[0][1]]


def probe(root,q,seeds):
    task=lab.host.Task(q,lab.loop.SOURCE,timeout=lab.loop.TIME_LIMIT)
    src=None; selected=[]; bag=[]; trace=[]
    def retrieve(req):
        nonlocal src,selected,bag
        src,_=lab.loop.read_head(root)
        if src.commit!=lab.previous.BASE or set(src.pages)!=lab.host.lab.SCOPE or req.source_id!=lab.loop.SOURCE:
            raise lab.host.Rejected("snapshot_policy")
        s=lab.loop.arguments.Search(req,src,lab.host.lab.cli.calls.lookup,trace,6,task.deadline,
                                    lab.loop.head_current,lab.loop.site_anchors)
        engine=lab.Inquiry(s)
        engine.step("oracle_index","local relations")
        cards=lab.catalogue(s)
        # Seeds belong to the diagnostic packer only; none go into assemble().
        for owner,kind,fragment in seeds:
            options=[c for c in cards if c.fn.node.name==owner and c.kind==kind and fragment in c.name]
            if len(options)!=1:
                continue
            try:
                engine.inspect(options[0],lab.structure(q,kind))
            except (lab.loop.arguments.Limit,lab.core.route.control.Gap):
                break
        bag=sorted(engine.links,key=lambda e:json.dumps(e["target"],ensure_ascii=False))
        selected=assemble(q,bag)
        ids=sorted({a["ref_id"] for e in selected for a in e["anchors"]})
        return lab.loop.packet(req,src,[dict(text=e["text"],anchors=e["anchors"]) for e in selected],
                               [s.items[k] for k in ids],None if ids else "unjoined_or_ambiguous")
    def verify(req,p,d,delivered):
        result=lab.host.verify_snapshot(src,req,p,d,delivered)
        lab.loop.head_current(src)
        return result
    receipt=task.run(retrieve,lab.host.propose,verify)
    packet=receipt.get("evidence_set",{})
    refs={i["ref_id"]:i["locator"] for i in packet.get("items",[])}
    rows=selected if receipt["state"]=="answered" else []
    return dict(state="partial" if rows else receipt["state"],snapshot=packet.get("snapshot_id"),
                claims=[dict(kind=e["kind"],text=e["text"],slot=None,refs=[refs[a["ref_id"]] for a in e["anchors"]])
                        for e in rows],steps=len(trace),actions=trace,relations=rows,provided=bag,
                reason=receipt.get("reason") or packet.get("analysis",{}).get("reason"),asked=False)
