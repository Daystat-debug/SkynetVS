"""Explicit lab launcher. No source paths or access profiles are accepted from a question."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import skynet_applicable_answer as publication
import skynet_hypothesis_lab as lab

if __name__=="__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    parser=argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--reply",help="Пересмотреть первоначальные обязательства Core 0.25")
    args=parser.parse_args()
    root=lab.host.lab.cli.pilot.ROOT
    if args.reply is None:
        out=lab.research(args.question,root)
    else:
        session=publication.Conversation(root,args.question)
        session.receive(args.reply)
        out=session.finish()
    print(json.dumps(out,ensure_ascii=False,indent=2))
