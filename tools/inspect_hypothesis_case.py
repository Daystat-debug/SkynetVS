"""Recreate a synthetic Git object and display the recorded answer with checked source lines."""
import argparse
import gzip
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_hypothesis_lab as ev


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("case")
    parser.add_argument("--arm",choices=ev.ARMS+ev.ORACLES,default="discriminate")
    options=parser.parse_args()
    data=ev.old.old.read(ev.DIR/"final.json")
    matches=[(group,c) for group in data for c in group["cases"] if c["id"]==options.case]
    if len(matches)!=1:
        parser.error("unknown case")
    group,case=matches[0]
    logs=json.loads(gzip.decompress((ev.DIR/"trace.json.gz").read_bytes()))[case["id"]]
    if options.arm not in logs:
        parser.error("arm absent in this case")
    out=logs[options.arm]
    print(case["question"],"\n",out["state"])
    with tempfile.TemporaryDirectory() as tmp:
        root=ev.old.old.clone(tmp)
        src,_=ev.fixture(root,group["source"])
        if out.get("snapshot") not in (None,src.commit):
            raise ValueError("snapshot_mismatch")
        print("Git",src.commit)
        for fact in out["facts"]:
            print("\n",fact["slot"]+1,fact["kind"],fact["owner"],fact.get("label") or "")
            for line in fact["texts"]:
                print(line)
            for key in fact["refs"]:
                item=ev.lab.host.checked_item(src,out["references"][key])
                ref=item["locator"]
                print(f'  {ref["path"]}:{ref["start"]}–{ref["end"]}',ref["blob_oid"][:12])
        for gap in out["gaps"]:
            print("Пункт",gap["slot"]+1,gap["reason"],gap.get("question") or "")
        ev.lab.loop.head_current(src)


if __name__=="__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    main()
