"""Reconstruct local constraints from the entire dialogue, including earlier choices."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import cognitive_reason as reason
from cl2_session import run


def assess(origin,history):
    text,ctx = origin["text"],origin["context"]
    facts = origin["facts"].copy()
    options = deepcopy(reason.language.read(text)["candidates"])
    row = dict(state="unsupported",answer=None)
    if not options:
        return row
    if any(f["kind"]!="duration" for f in facts):
        raise ValueError("duration-only fixture")
    for event in history:
        q,a = event["before"]["question"],event["reply"]
        kind = q["kind"]
        if type(a)!=str:
            return dict(row,state="invalid_reply")
        if kind in {"sense","scope"} and a in q["groups"]:
            options = [options[k] for k in q["groups"][a]]
        elif kind=="count" and (n:=reason.language.lexical.quantity(a)) and 1<=n<=4:
            options = deepcopy(options)
            for c in options:
                c["tree"][1][q["index"]][1] = n
                c["terms"][q["index"]]["count"] = n
        elif kind=="duration" and a.isascii() and a.isdecimal() and (
                len(a)<=5 and 1<=int(a)<=86400 and str(int(a))==a):
            facts.append(dict(id=q["ticket"],context=ctx,name=q["name"],kind=kind,value=a))
        else:
            return dict(row,state="invalid_reply",remaining=options)
    row.update(remaining=options)
    if len(options)>1:
        return dict(row,state="ambiguous",question=reason.split(text,options,"pending"))
    c, = options
    for i,(name,count) in enumerate(c["tree"][1]):
        if count is None:
            return dict(row,state="missing_count",question=reason.prompt("pending","count",
                f"Сколько повторов занятия «{name}» учитывать (1–4)?",index=i))
    proof,gap = reason.build_proof(text,c,ctx,facts)
    if gap:
        row.update(state=gap["state"],gap=gap)
        if gap["state"]=="missing":
            row.update(question=reason.prompt("pending","duration",
                f"Сколько секунд занимает «{gap['name']}»?",name=gap["name"]))
        return row
    ob = proof["obligation"]
    ob.update(context=ctx,bindings=[])
    if not reason.verify(proof,ctx,facts,c["tree"]):
        raise ValueError("proof")
    ans = ob["total"] if ob["limit"] is None else ob["total"]<=ob["limit"]
    return dict(row,state="answer",answer=ans,proof=proof)


def dispatch(request):
    if "continuous" in request:
        result = run(dict(origin=request["origin"]),assess)
        for reply in request["continuous"]:
            saved = result["saved"]
            result = run(dict(**result,context=saved["origin"]["context"],
                              ticket=saved["current"]["question"]["ticket"],reply=reply),assess)
        return result
    return run(request,assess)


if __name__=="__main__":
    reason.language.serve(dispatch)
