"""Audit provenance, negative controls and material boundaries, independent of quality ratings."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import sys
import subprocess

sys.path.insert(0,str(Path(__file__).resolve().parent))
import core48_context as lab
import core47_fragments as memory
import score_core48 as score

def check(panel):
    book=lab.read("packets.json")
    gold=lab.read("rubrics.json")
    rows=score.load(panel)
    assert rows.keys()==book.keys()==gold.keys()
    src=lab.Source()
    old=memory.prior.generator().p.ins.ledger.active
    digest=memory.digest(sorted(old.items()))
    prior=memory.prior.lab.read(memory.DIR/"input-audit.json")
    assert len(old)==prior["active_records"] and digest==prior["active_records_sha256"]
    counts=Counter(c["status"] for c in gold.values())
    assert counts==dict(supported=24,unknown=2,ambiguous=2,runtime=2,missing=2)
    hist=subprocess.check_output(["git","ls-tree","-r","--name-only",lab.BASE,"docs/maintenance"]).decode().splitlines()
    historic=[p for p in hist if any(f"/core_{n:02}/" in p for n in [17,*range(28,48)])
              and p.endswith((".md",".json",".txt",".json.gz"))]
    text={p:[] for p in historic}
    questions={k:v["question"].casefold() for k,v in book.items()}
    for path in historic:
        raw=subprocess.check_output(["git","cat-file","blob",lab.BASE+":"+path])
        if path.endswith(".gz"):
            raw=gzip.decompress(raw)
        decoded=raw.decode("utf-8-sig").casefold()
        for k,q in questions.items():
            if q in decoded:
                text[path].append(k)
    overlaps={p:v for p,v in text.items() if v}
    assert not overlaps,overlaps
    assert len(set(questions.values()))==32
    test_rejections=0
    links=set()
    for k,item in rows.items():
        assert len(item["items"])==4
        if panel=="context":
            assert item["items"]==src.packet(book[k]["cards"])
            assert set(gold[k]["need"])<=set(item["items"])
        for v in item["items"].values():
            loc=v["locator"]
            assert lab.closure.lab.host.checked_item(src.src,loc)["text"]==v["text"]
            links.add(loc["id"])
            invalid=dict(loc,excerpt_sha256="0"*64)
            try:
                lab.closure.lab.host.checked_item(src.src,invalid)
            except lab.closure.lab.host.Rejected:
                test_rejections+=1
            else:
                raise ValueError("invalid citation accepted")
        for a,out in item["proofs"].items():
            for claim in out["claims"]:
                for ref in claim["refs"]:
                    lab.closure.lab.host.checked_item(src.src,ref)
                    assert any(c["locator"]["path"]==ref["path"] and c["locator"]["start"]<=ref["start"]<=
                               ref["end"]<=c["locator"]["end"] for c in item["items"].values())
            if a.endswith("-initial"):
                assert not out["accepted"]
    return dict(snapshot=lab.BASE,blobs=dict(src.src.manifest),question_counts=counts,
                prior_materials_checked=len(historic),exact_old_questions=overlaps,
                verified_card_instances=4*len(rows),distinct_spans=len(links),tampered_refs_rejected=test_rejections,
                confirmed_records=len(old),confirmed_memory_sha256=digest)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("panel",choices=("context","automatic"))
    cli.add_argument("action",choices=("record","verify"))
    args=cli.parse_args()
    report=check(args.panel)
    path=lab.DIR/(args.panel+"-audit.json")
    if args.action=="record":
        with path.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(report,f,ensure_ascii=False,indent=2)
            f.write("\n")
    else:
        assert json.loads(path.read_text(encoding="utf-8"))==report
