"""Additional oracle: a trusted selector supplies a node handle instead of the owner name."""
import argparse
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_relation_inquiry as ev


def run(write):
    results={}
    original=ev.lab.rank_cards
    with ev.real.workspace() as (root,src):
        for case in ev.real.read(ev.DIR/"final.json"):
            if not case.get("diagnostic"):
                continue
            owner,card_type,fragment=case["diagnostic"]["seeds"][0]
            case_results={}
            def known_object(question,cards,kind,hints):
                selected=[c for c in cards if c.fn.node.name==owner and c.kind==card_type and fragment in c.name]
                if len(selected)!=1:
                    raise ValueError(("object handle not unique",owner,card_type,fragment))
                # Giving a known identity replaces nomination only. No facts are injected into the planner.
                ranked=original(question,selected,kind,hints)
                return [(max(score,5),card) for score,card in ranked]
            with patch.object(ev.lab,"rank_cards",known_object):
                for name,hints in (("object",{}),("object_and_kind",{"kind":case["kind"]})):
                    out=ev.lab.investigate(root,case["q"],hints)
                    case_results[name]=dict(answer=out,score=ev.grade(out,case,src))
            results[case["id"]]=case_results
    ev.archive("known_objects.json.gz",results,write)
    for name in ("object","object_and_kind"):
        scores=[case[name]["score"] for case in results.values()]
        print(name,{k:sum(s[k] for s in scores) for k in ("facts","required","complete_chain","full","foreign","steps")})


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("record","verify"))
    run(parser.parse_args().mode=="record")
