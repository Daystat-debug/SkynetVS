"""Separate replay of the four published historical failures using the frozen 0.24 mechanism."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_goal_revision as lab


def install(root,base,source):
    raw,_=lab.ev.old.blob(root,base,lab.ev.old.RANK)
    lab.ev.archive.prior_eval.checkout_fixture(root,base,raw+("\n".join(source)+"\n").encode())


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=("record","verify"))
    mode=cli.parse_args().mode
    original=lab.historical()
    results={}
    ctx=lab.prior.policy.Context()
    ctx.update([["open","север"],["set","стенд","основной"],["set","режим","авто"]])
    with tempfile.TemporaryDirectory() as tmp:
        root=lab.old.clone(tmp)
        panel=lab.old.read(lab.DIR.parent/"core_20/final.json")
        install(root,panel["base"],panel["fixtures"]["C"])
        q=original["C4"]["question"]
        label=panel["targets"]["C4"][3]
        results["C4-known-object"]=lab.run(root,q,"objects",None,None,ctx,[],None,("objects",[label]))
        panel=lab.old.read(lab.DIR.parent/"core_21/final.json")
        group=panel["groups"][1]
        install(root,panel["base"],group["source"])
        for c in group["cases"]:
            if c["id"] not in ("A3","A7"):
                continue
            inv=lab.goals.Investigation(root,c["question"])
            first=inv.answer()
            prompt=inv.prompt()
            event=None
            if prompt:
                reply=lab.old.prior.simulate(prompt,c["user"],"choice")
                if reply.startswith("#"):
                    n=int(reply[1:])-1
                    event=(["clarify_object",prompt["part"],prompt["options"][n]] if prompt["axis"]=="object"
                           else ["clarify_kind",prompt["part"],lab.goals.KINDS[n]])
            out=inv.continue_task(event)
            results[c["id"]]=dict(first=first,prompt=prompt,event=event,final=out)
    with tempfile.TemporaryDirectory() as tmp,closing(sqlite3.connect((lab.prior.DIR/"experience.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        workspace=lab.prior.Workspace(tmp,lab.old.read(lab.prior.DIR/"acquisition.json"))
        root,_,_=workspace.source(ctx.project,"without_caller")
        results["F1"]=lab.run(root,original["F1"]["question"],"ledger",None,None,ctx,lab.old.AsOf(db,64).records(),None,None)
    for key,r in results.items():
        assert r["first"]["snapshot"]==original[key.split("-")[0]]["snapshot"]
        print(key,r["final"]["state"],[(p["kind"],len(p["direct"]),len(p["claims"])) for p in r["final"]["parts"]])
    lab.old.artifact(lab.DIR/"historical_replay.json.gz",results,mode=="record")


if __name__=="__main__":
    main()
