"""Supplemental diagnostic. Alternative named paths are proposals, never edges or evidence."""
import argparse
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_hypothesis_lab as ev


def guided(root,question,suggestions):
    class PathMenu(ev.lab.Inquiry):
        def add(self,i,e,path):
            # A suggestion can focus an actual verified incoming-site search.
            # No Site object, branch polarity, literal value or line comes from the menu.
            actual=[n.caller.node.name for n in path]+[e.fn.node.name]
            spec=self.specs[i]
            if any(h["goal"]==spec["kind"] and h["label"]==e.label and h["path"][0]==spec["origin"]
                   and h["path"][-len(actual):]==actual for h in suggestions):
                super().add(i,e,path)

    with patch.object(ev.lab,"Inquiry",PathMenu):
        return ev.lab.research(question,root,"discriminate")


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify"))
    mode=ap.parse_args().mode
    group=ev.old.old.read(ev.DIR/"path_menu.json")
    scores,logs={},{}
    with tempfile.TemporaryDirectory() as tmp:
        root=ev.old.old.clone(tmp)
        src,_=ev.fixture(root,group["source"])
        pins=ev.pin_map(src)
        for c in group["cases"]:
            scores[c["id"]],logs[c["id"]]={},{}
            for arm in ("autonomous","hypotheses"):
                out=(guided(root,c["question"],c["suggestions"]) if arm=="hypotheses" else
                     ev.lab.research(c["question"],root))
                scores[c["id"]][arm]=ev.score(c,out,src,pins,group["truth"],arm)
                logs[c["id"]][arm]=out
    for name,data in (("path_menu_scores.json",scores),("path_menu_trace.json.gz",logs)):
        ev.old.old.artifact(ev.DIR/name,data,mode=="record")
    for arm in ("autonomous","hypotheses"):
        print(arm,[(i,r[arm]["full"],r[arm]["steps"],r[arm]["verified_refutations"]) for i,r in scores.items()])


if __name__=="__main__":
    main()
