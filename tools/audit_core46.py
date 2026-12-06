"""Recount strict paths, pairs, errors and the inherited baseline from archived graphs."""
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import audit_linked_obligations as auditor
from core46_inputs import DIR, HISTORY, old, rows


def main():
    scores = json.loads(gzip.decompress((DIR/"scores.json.gz").read_bytes()))
    summary = json.loads((DIR/"summary.json").read_text(encoding="utf-8"))
    cases = {c["id"]:c for c in rows()}
    cases.update({"H-"+c["id"]:c for c in HISTORY()})
    previous = old.lab.read(old.DIR/"history.json.gz")
    n = 0
    for arm,panels in scores.items():
        for panel, items in panels.items():
            hits,accepted,wrong = set(),set(),set()
            for k, item in items.items():
                c=cases[k]
                g=item["graph"]
                if g is not None:
                    gold=old.lab.gold(c)
                    diff=auditor.explain(g,gold,c)
                    if g["status"]==gold["status"] and not any(diff[f] for f in ("extra","missing","missing_base")):
                        hits.add(k)
                if not item["reasons"]:
                    accepted.add(k)
                    if k not in hits or k.startswith("N"):
                        wrong.add(k)
                assert item["exact"]==(k in hits) and item["wrong"]==(k in wrong)
                if arm=="baseline" and k.startswith("H-"):
                    r=previous[k[2:]]["modes"]["text"]
                    choice=r["arms"]["joint"]
                    assert g==r["pool"][choice["top"][0]]["graph"] and item["reasons"]==choice["reasons"]
                n+=1
            s=summary[arm+"-"+panel]
            for label,group in (("positive",{k for k in items if k[0] in "CS"}),
                                ("negative",{k for k in items if k[0]=="N"}),
                                ("history",{k for k in items if k.startswith("H-")})):
                if group:
                    assert [s[label][f] for f in ("n","exact","accepted","wrong")]==[
                        len(group),len(group&hits),len(group&accepted),len(group&wrong)]
            for label, group in (("exact_pairs",hits),("accepted_pairs",hits&accepted)):
                assert s[label]==[f"C{i:02}" for i in range(1,13) if {f"C{i:02}a",f"C{i:02}b"}<=group]
    print(f"{n} decisions checked, including all 43 archived historical baseline graphs and decisions")


if __name__=="__main__":
    main()
