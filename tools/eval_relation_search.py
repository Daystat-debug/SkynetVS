"""Run frozen Core 0.37 arms and grade the blinded envelopes outside the search boundary."""
import argparse
import ast
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_dependency_closure as history
import skynet_relation_search as engine
from skynet_relation_view import authentic_view, public_view

DIR = history.DIR.parent / "core_37"
load = history.prev.earlier.load


def archive(name, value, record):
    path = DIR / name
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    if record:
        with path.open("xb") as stream:
            stream.write(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw + b"\n")
    else:
        stored = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes().strip()
        if raw != stored:
            raise ValueError(f"replay differs: {name}")


def controls(record):
    history.save("controls.json.gz", history.controls(), False)
    history.save("regressions.json.gz", history.regressions(), False)
    src = engine.core.Snapshot()
    c = next(c for c in load(history.DIR / "questions.json") if c["id"] == "A02")
    address, q = c["address"], c["q"]
    ob = engine.old.Obligation.from_question(q, c["form"])
    proof = engine.core.run(src,q,address,c["form"],"obligation",6)
    view = public_view(src,address,ob,proof)
    assert view["state"] == "answered"
    report = dict(original=proof, public=view, changes={})
    for key in ("contradiction", "extra_claim", "changed_reference"):
        changed = copy.deepcopy(proof)
        extra = " При тех же условиях это выражение здесь не вычисляется."
        if key == "contradiction":
            changed["claims"][0]["text"] += extra
        elif key == "extra_claim":
            changed["claims"].append(dict(text=extra,refs=proof["claims"][0]["refs"]))
        else:
            changed["claims"][0]["refs"][0]["start"] += 1
        old = history.check(src,address,ob,changed)
        safe = public_view(src,address,ob,changed)
        assert not safe["claims"] and safe["state"] == "insufficient"
        if key != "changed_reference":
            assert old["closed"]
        report["changes"][key] = dict(claims=changed["claims"],old=old,public=safe)
    for key in ("appended_text","changed_fact","unknown_field"):
        forged = copy.deepcopy(view)
        if key == "appended_text":
            forged["claims"][0]["text"] += extra
        elif key == "changed_fact":
            forged["results"][0]["fact"]["value"] = "None"
        else:
            forged["results"][0]["fact"]["comment"] = extra
        assert not authentic_view(src,address,ob,proof,forged)
        report["changes"][key] = dict(forged=forged,accepted=False)
    trees = {p:ast.parse(raw) for p,raw in src.raw.items()}
    row = next(r for r in engine.lab.candidates(trees) if r.subject==address)
    binding,_ = engine.syntax_relation(row,engine.Query("origin","audio","unknown","level"),ob)
    accepted = public_view(src,address,ob,proof,binding,"origin")
    assert accepted["state"]=="answered" and accepted["relation"]==binding
    for field in ("source","target","kind","projection","subject"):
        forged = {**binding, field:"opposite"}
        safe = public_view(src,address,ob,proof,forged,"origin")
        assert safe["state"]=="insufficient" and not safe["claims"]
        report["changes"]["binding_"+field] = dict(binding=forged,public=safe)
    archive("controls.json.gz", report, record)


def series(record):
    src = engine.core.Snapshot()
    cases, rubric = [load(DIR/name) for name in ("questions.json","rubric.json")]
    assert len(cases) == len({c["q"] for c in cases}) == len(rubric) == 16
    assert {c["id"] for c in cases} == set(rubric)
    assert {c["hint"]["kind"][0] for c in cases} == set(engine.KINDS)
    assert len({c["area"] for c in cases}) >= 2
    for stage in range(32,37):
        folder = DIR.parent / f"core_{stage}"
        path = next(p for p in (folder/"panel.json", folder/"questions.json") if p.exists())
        assert not {c["q"] for c in cases} & {c["q"] for c in load(path)}
    trees = {p:ast.parse(raw) for p,raw in src.raw.items()}
    rows = {tuple(r.subject):r for r in engine.lab.candidates(trees)}
    traces, scores, answers, times = {}, {}, {}, {}
    pairs = [(b,m) for b in (6,12) for m in engine.MODES]
    for i,c in enumerate(cases):
        k, q, form, hint = (c[field] for field in ("id","q","form","hint"))
        assert set(c) == {"id","q","area","form","hint"}
        gold = rubric[k]
        address = gold["binding"]["subject"]
        assert address in [r.subject for r in rows.values()] and gold["facts"]
        ob = engine.old.Obligation.from_question(q,form)
        traces[k], scores[k], answers[k], times[k] = {}, {}, {}, {}
        offset = i % len(pairs)
        for b,m in pairs[offset:]+pairs[:offset]:
            start = perf_counter()
            result = engine.run(src,q,form,hint,m,b,**({"address":address} if m=="known" else {}))
            elapsed = perf_counter()-start
            search,proof,view = (result[n] for n in ("search","proof","public"))
            history.prev.audit(src,proof,elapsed,b)
            if proof["selected"]:
                history.prev.audit_exclusions(proof,rows[tuple(proof["selected"])],ob,trees)
            if view["state"]=="answered":
                assert history.check(src,proof["selected"],ob,proof)["closed"]
                assert view["relation"] == search["binding"]
            ids = {a["id"] for a in proof["evidence"]}
            assert all(a["ref_id"] in ids for a in search.get("witnesses",[]))
            score = history.prev.grade({**proof, **view},gold)
            binding = search["binding"] == gold["binding"]
            full = binding and score["full"]
            tag = f"{b}/{m}"
            scores[k][tag] = dict(relation=binding,address=proof["selected"]==address,
                                  top3=any(e["subject"]==address for e in search["top"]) if m!="known" else None,
                                  content=score["content"],hits=score["hits"],state=view["state"],
                                  full=full,false_full=view["state"]=="answered" and not full,
                                  foreign=bool(view["claims"]) and not binding,
                                  partial_content=any(score["hits"]) and not full,
                                  refusal=not view["claims"],closure=proof.get("closure"),
                                  steps=proof["steps"],evidence=proof["evidence_count"])
            traces[k][tag] = result
            token = hashlib.sha256(f"37/{k}/{tag}".encode()).hexdigest()[:12]
            answers[k][token] = dict(question=q, **view)
            times[k][tag] = round(elapsed*1000,3)
    for name,value in (("trace.json.gz",traces),("scores.json",scores),("answers.json.gz",answers)):
        archive(name,value,record)
    if record:
        archive("latency_ms.json",times,True)
    for b,m in pairs:
        print(b,m, [sum(r[f"{b}/{m}"][f] for r in scores.values())
                    for f in ("relation","content","full","false_full","foreign","refusal")])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("verify","record"))
    cli.add_argument("series", choices=("controls","final"))
    opt = cli.parse_args()
    (controls if opt.series=="controls" else series)(opt.action=="record")
