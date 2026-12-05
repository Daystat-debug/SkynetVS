"""Render blinded review packets and audit the information supplied to the local oracle."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_relation_inquiry as ev


def evaluate(write):
    data=json.loads(gzip.decompress((ev.DIR/"trace.json.gz").read_bytes()))
    panel=ev.real.read(ev.DIR/"final.json")
    scores=ev.real.read(ev.DIR/"scores.json")
    review=[]
    key={}
    oracle={}
    with ev.real.workspace() as (_,src):
        locators={}
        def locate(anchor):
            ref_id=anchor["ref_id"]
            if ref_id in locators:
                return locators[ref_id]
            lo,hi=anchor["lines"]
            for path,source in src.snapshot.sources.items():
                if hi<=len(source.splitlines()):
                    ref=ev.lab.host.lab.cli.calls.cited(src,path,lo,hi)
                    if ref["id"]==ref_id:
                        ev.lab.host.checked_item(src,ref)
                        locators[ref_id]=ref
                        return ref
            raise ValueError(("unverified oracle anchor",anchor))
        for c in panel:
            ident=c["id"]
            if c.get("diagnostic"):
                out=data[ident]["local"]
                bag=out["provided"]
                supplied=[]
                for i,atom in enumerate(c["atoms"]):
                    path,line=ev.resolve(src,atom)
                    for e in bag:
                        refs=[locate(a) for a in e["anchors"]]
                        if (all(re.search(p,e["text"],re.I) for p in atom[4]) and
                            any(r["path"]==path and r["start"]<=line<=r["end"] for r in refs)):
                            supplied.append(i)
                            break
                oracle[ident]=dict(supplied=supplied,required=len(c["atoms"]),bag_size=len(bag),
                                   delivered=scores[ident]["local"]["hit"],
                                   connected=scores[ident]["local"]["connected"])
            if ident not in ("N01","N04","N07","N10","N13","N16","N18","N24"):
                continue
            answers=[]
            for arm in ("relations","joint","lexical"):
                token=hashlib.sha256(("review-v1/"+ident+"/"+arm).encode()).hexdigest()[:10]
                key[token]=[ident,arm]
                out=data[ident][arm]
                answers.append(dict(code=token,status=out["state"],reason=out.get("reason"),
                                    claims=[dict(text=x["text"],links=[r["url"] for r in x["refs"]])
                                            for x in out["claims"]]))
            source_notes=[]
            for atom in c["atoms"]:
                path,line=ev.resolve(src,atom)
                source_notes.append(dict(file=path,line=line,operation=atom[3],
                                         source=src.snapshot.sources[path].splitlines()[line-1].strip()))
            review.append(dict(id=ident,question=c["q"],source_notes=source_notes,
                               answers=sorted(answers,key=lambda a:a["code"])))
    ev.archive("local_supply.json",oracle,write)
    ev.archive("review_key.json",key,write)
    ev.archive("blind_review.json",dict(instructions="Для каждого ответа оцените объект, обязательные звенья, "
               "связность и ограничения. Отметьте пропуски, чужие утверждения, неподтверждённую причинность и "
               "соответствие статуса. Проверьте исходник по ссылке и при необходимости добавьте пропущенные "
               "пункты рубрики. Верните замечания с кодом ответа. Порядок вариантов перемешан.",
               commit=ev.real.lab.BASE,cases=review),write)
    print(len(review),"blinded questions;",len(key),"responses;",len(oracle),"oracle input audits")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("record","verify"))
    evaluate(parser.parse_args().mode=="record")
