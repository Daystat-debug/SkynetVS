"""Run one autonomous laboratory question against the accepted, unchanged real snapshot."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_real_inquiry as ev


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--area",choices=("index","windows"),default="index")
    args=ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    with ev.workspace() as (root,src):
        out,plan=ev.lab.run(root,args.question,"joint",None,("lab",args.area),ev.read(ev.DIR/"public_memory.json"))
        ev.check(out,src)
        print(out["state"],out["plan"],src.commit)
        for c in out["claims"]:
            print(c["text"])
            print(*(r["url"] for r in c["refs"]),sep="\n")
        if out.get("reason"):
            print(out["reason"])
        for g in (out.get("details") or {}).get("gaps",[]):
            if g.get("question"):
                print(g["question"])
        if plan and plan.prompt():
            print("Уточнение:",plan.prompt())
