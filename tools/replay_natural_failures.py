"""Historical R7 and controlled failures. No new control items or changes to the evaluator."""
import argparse
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_natural_revision as lab

old=lab.old


def replay(tmp):
    fixture=old.old.read(old.prior.DIR/"acquisition.json")
    source=old.old.read(old.DIR/"source.json")
    ws=old.prior.Workspace(tmp,dict(fixture,functions=source,projects=["history"]))
    root,targets,offset=ws.source("history","original")
    r=next(r for r in old.old.read(old.DIR/"final.json") if r["id"]=="R7")
    src,_=old.d.loop.read_head(root)
    result={}
    for name in ("core24","natural"):
        plan=(old.goals.Investigation if name=="core24" else lab.natural.Conversation)(root,r["q"])
        if name=="natural":
            plan.receive("Замени первый объект на «Стекло размечено».")
            out=plan.finish()
        else:
            out=plan.continue_task(r["edit"])
        result[name]=dict(snapshot=src.commit,slots=plan.slots,score=old.score(out,r["final"],targets,src,root,offset),
                          answer=out,history=plan.history,steps=plan.first_steps+plan.second_steps)
    for fault in ("tool_error","cannot_start","deadline","expired_publication","changed_head","damaged_ref"):
        root,_,_=ws.source("history","original")
        p=lab.natural.Conversation(root,"Где записано «Стекло размечено»? Где записано «Эскиз одобрен»?")
        first=p.answer()
        p.receive("Для второго нужны аргументы.")
        if fault=="damaged_ref":
            next(iter(p.bank.values()))[0]["refs"][0]["id"]="invalid"
        def failed(*args,**kwargs):
            if fault=="changed_head":
                ws.source("history","shift")
            if fault=="cannot_start":
                raise OSError("synthetic failure")
            return dict(state="failed",reason="deadline" if fault=="expired_publication" else fault,
                        claims=[],steps=[],snapshot=None)
        with patch.object(old.d.loop,"investigate",side_effect=failed) as call:
            if fault=="expired_publication":
                with patch.object(lab.natural,"monotonic",side_effect=(0,old.d.loop.TIME_LIMIT)):
                    out=p.finish()
            else:
                out=p.finish()
        if fault in ("tool_error","cannot_start","deadline"):
            assert out["state"]=="partial" and out["parts"][0]==first["parts"][0] and not out["parts"][1]["direct"]
            assert out["reason"].startswith("continuation_incomplete:")
        else:
            assert out["state"]=="failed" and not out["parts"]
        assert call.call_count==int(fault!="damaged_ref")
        result[fault]=dict(answer=out,attempts=call.call_count,initial=first)
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=("record","verify"))
    with tempfile.TemporaryDirectory() as tmp:
        data=replay(tmp)
    old.old.artifact(lab.DIR/"historical_and_faults.json.gz",data,cli.parse_args().mode=="record")
    print("R7",data["core24"]["score"]["facts"],data["natural"]["score"]["facts"],"six controlled failures")
