"""Frozen 0.38 regression and oracle-span diagnostics, separate from 0.39 training."""
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_learned_relation as previous
import skynet_learned_relation as old


def diagnose():
    model = json.loads(gzip.decompress((previous.DIR/"model.json.gz").read_bytes()))
    archive = json.loads(gzip.decompress((previous.DIR/"trace.json.gz").read_bytes()))
    out = {}
    for case in previous.load(previous.DIR/"final.json"):
        q,truth = case["q"],case["hint"]
        answers = {str(t):previous.predict("trained",q,None,model,{"trained":t}) for t in (0,2,5)}
        assert answers["5"]==archive[case["id"]]["trained"]["interpretation"]
        probes = {}
        if truth:
            words,all_spans = old.spans(q,model["width"])
            orientation = {}
            for role,(value,quote) in truth.items():
                span = next((s for s in all_spans if s.quote==quote),None)
                tag = None
                if span:
                    v = old.scores(model["tags"],old.lexical(span.words))
                    tag = max(v,key=v.get) if v else "O"
                    if role in ("source","target"):
                        votes = old.scores(model["roles"],old.role_features(words,span,truth["kind"][0]))
                        orientation[role]=votes["source"]-votes["target"]
                head = "entity" if role in ("source","target") else role
                probes[role] = dict(predicted=tag,correct=tag==head+"/"+value)
            probes["roles_oracle"] = (len(orientation)==2 and orientation["source"]>orientation["target"])
        out[case["id"]]=dict(answers=answers,oracle=probes)
    return out


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("record","verify"))
    args=parser.parse_args()
    previous.save(previous.DIR.parent/"core_39","diagnostic_038.json.gz",diagnose(),args.action=="record")
