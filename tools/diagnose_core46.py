"""Post-measurement component readout. Never repairs a proposal or changes primary scores."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_core46 as exp

DIR = exp.DIR
FIELDS = exp.FIELDS


def original(record, arm):
    if arm == "baseline":
        g=record["graph"]
        return {"base":g["base"],"edges":[[n["owner"],n["relation"],
                ("!" if n["negative"] else "")+n["value"],n["quote"]] for n in exp.sm.edges(g)]}
    try:
        return json.loads(record["output"],object_pairs_hook=exp.unique_keys)
    except (ValueError,TypeError):
        return None


def components(obj):
    if not isinstance(obj,dict):
        obj={}
    base=obj.get("base")
    fields={f:v[0] for f,v in base.items() if f in FIELDS and exp.strings(v,2)} if isinstance(base,dict) else {}
    edges=obj.get("edges")
    parents={}
    paths=[]
    if isinstance(edges,list):
        for index,row in enumerate(edges,1):
            if not exp.strings(row,4):
                continue
            owner,rel,value,quote=row
            parent=(owner,) if owner in exp.sm.ROOTS else parents.get(owner)
            if parent is None or rel not in exp.sm.RELATIONS:
                continue
            path=parent+((rel,value),)
            parents[f"e{index}"]=path
            paths.append((path,quote))
    return fields,paths


def counts(rows,arm,cases):
    fields=Counter()
    all_base=0
    metrics={}
    parsed=0
    for r in rows:
        c=cases[r["id"]]
        obj=original(r,arm)
        parsed+=isinstance(obj,dict)
        actual,paths=components(obj)
        g=exp.lab.gold(c)
        expected,want=components(original({"graph":g},"baseline"))
        fields.update(f for f in expected if actual.get(f)==expected[f])
        all_base+=actual==expected
        for key, select, project in (
            ("owner_cited",lambda p:True,lambda p:(p[0][:-1],p[1])),
            ("semantic_paths",lambda p:True,lambda p:p[0]),
            ("signed_negative",lambda p:p[0][-1][1].startswith("!"),lambda p:p[0]),
            ("sequence",lambda p:p[0][-1][0] in ("before","after","during"),lambda p:p[0]),
            ("nested",lambda p:len(p[0])>2,lambda p:p[0]),
            ("open_path_and_quote",lambda p:p[0][-1][1]=="?",lambda p:p),
        ):
            target,found=[Counter(project(p) for p in group if select(p)) for group in (want,paths)]
            counter=metrics.setdefault(key,Counter())
            counter.update(hit=sum((target & found).values()),expected=sum(target.values()),
                           proposed=sum(found.values()))
    return dict(n=len(rows),json_object=parsed,all_base_ids=all_base,field_ids=fields,metrics=metrics)


def main(verify):
    raw=json.loads(gzip.decompress((DIR/"records.json.gz").read_bytes()))
    cases={c["id"]:c for c in exp.inputs.rows()}
    cases.update({"H-"+c["id"]:c for c in exp.inputs.HISTORY()})
    out={}
    for arm in ("baseline","qwen","nemotron"):
        first=raw[arm+"-primary"]["data"]
        groups={name:[r for r in first if r["id"][0] in prefix] for name,prefix in
                (("positive","CS"),("negative","N"),("history","H"))}
        report={name:counts(rows,arm,cases) for name,rows in groups.items()}
        repeat=raw[arm+"-repeat"]["data"]
        by_id={r["id"]:r for r in first}
        report["identical_json_objects"]=sum(isinstance(original(r,arm),dict) and
            original(r,arm)==original(by_id[r["id"]],arm) for r in repeat)
        if arm!="baseline":
            report["identical_output_text"]=sum(r["output"]==by_id[r["id"]]["output"] for r in repeat)
        out[arm]=report
    if verify:
        assert json.loads((DIR/"components.json").read_text(encoding="utf-8"))==out
    else:
        exp.inputs.write("components.json",out)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify"))
    main(cli.parse_args().action=="verify")
