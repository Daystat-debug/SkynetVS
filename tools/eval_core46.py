"""Decode text proposals without labels, then score linked graphs using the frozen 0.44 rubric."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core46_inputs as inputs
from core46_inputs import DIR, old

lab = old.lab
sm = lab.sm
FIELDS = old.model.FIELDS


def generator():
    return old.model.Generator(sm.Parser(lab.inspector(), lab.read(lab.DIR / "model.json.gz")),
                               lab.read(old.DIR / "compatibility.json"))


def unique_keys(items):
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("duplicate keys")
    return values


def decode(q, raw):
    obj = json.loads(raw, object_pairs_hook=unique_keys)
    if not isinstance(obj, dict) or set(obj) != {"base", "edges"}:
        raise ValueError("schema")
    base, edges = obj["base"], obj["edges"]
    if not isinstance(base, dict) or set(base) - set(FIELDS) or not isinstance(edges, list):
        raise ValueError("fields")
    for item in base.values():
        if not strings(item, 2) or item[1] not in q:
            raise ValueError("base citation")
    nodes = []
    for edge in edges:
        if not strings(edge, 4):
            raise ValueError("edge shape")
        owner, rel, atom, quote = edge
        owners = sm.ROOTS | {"unresolved"} | {f"e{i+1}" for i in range(len(nodes))}
        if owner not in owners or rel not in sm.RELATIONS or q.count(quote) != 1:
            raise ValueError("edge reference or citation")
        if atom.startswith("!!") or atom == "!":
            raise ValueError("sign")
        if rel == "denotes" and atom == "?" and owner in sm.FIELDS:
            if base.get(sm.FIELDS[owner]) != ["unresolved", quote]:
                raise ValueError("inconsistent open endpoint")
        nodes.append(sm.node(owner,rel,atom,quote,q.index(quote)))
    return sm.graph(q, base, nodes)


def strings(value, n):
    return isinstance(value, list) and len(value) == n and all(isinstance(s,str) and s for s in value)


def text_only(gen, q):
    raw, domain = gen.p.ins.decode(q)
    pool, trace, lexical = gen.generate(q, raw["hint"] if raw else {}, domain)
    choice = gen.choose(pool,"joint",trace,lexical)
    return pool[choice["top"][0]]["graph"], choice["reasons"]


def gate(gen, q, graph):
    if graph["status"] != "complete":
        return ["partial"]
    domain = graph["base"]["domain"][0]
    lexical, _ = gen.anchors(q, domain)
    reasons = []
    if not all(gen.licensed(graph["base"], f, lexical) for f in FIELDS):
        reasons.append("base_without_witness")
    if gen.p.open_slots(q,domain):
        reasons.append("possible_open_term")
    nodes = sm.edges(graph)
    for n in nodes:
        uses = gen.p.bank.get(n["quote"].casefold(), [])
        if not any((t[1],t[2],t[3]) == (n["relation"],n["value"],"neg" if n["negative"] else "pos")
                   for t, _ in uses):
            reasons.append("facet_without_witness")
            break
    if any(not any(n["start"] <= a and b <= n["end"] for n in nodes)
           for a,b in gen.p.known_spans(q,domain)):
        reasons.append("missing_known_facet")
    return reasons


def paths(g):
    parents = {}
    out = []
    for n in sm.edges(g):
        parent = parents.get(n["owner"], (n["owner"],))
        semantic = (n["relation"], n["value"], n["negative"])
        parents[n["id"]] = parent + (semantic,)
        out.append((parent, semantic, n["quote"]))
    return out


def assess(case, graph, reasons, observed_base=None):
    expected = lab.gold(case)
    # Invalid output contributes zero hits, including to questions without modifiers.
    actual = graph or sm.graph(case["q"], {}, [])
    score = lab.grade(actual, expected, case)
    base = actual["base"] if observed_base is None else observed_base
    fields = {f: strings(base.get(f), 2) and base[f][0] == value and
              base[f][1] in case.get("quotes", {}).get(f, [quote])
              for f,(value,quote) in expected["base"].items()}
    wanted, got = paths(expected), paths(actual)
    metrics = {}
    for label, selection, projection in (
        ("owner", lambda n: True, lambda n: (n[0],n[2])),
        ("negation", lambda n: n[1][2], lambda n:n),
        ("sequence", lambda n:n[1][0] in ("before","after","during"), lambda n:n),
        ("nested", lambda n:len(n[0]) > 1, lambda n:n),
        ("open", lambda n:n[1][1]=="?", lambda n:n),
        ("facets", lambda n:True, lambda n:n)):
        want, have = [Counter(projection(n) for n in group if selection(n)) for group in (wanted,got)]
        metrics[label] = [sum((want & have).values()),sum(want.values()),sum(have.values())]
    exact = graph is not None and score["full"]
    return dict(graph=graph, reasons=reasons, accepted=not reasons, exact=exact,
                wrong=not reasons and (not exact or expected["status"]!="complete"),
                fields=fields, metrics=metrics)


def baseline(stand, panel):
    import psutil
    from run_core46_local import resource_sampler
    import threading
    proc = psutil.Process()
    folder = stand / "runs" / ("baseline-"+panel)
    folder.mkdir()
    stop = threading.Event()
    sampler = threading.Thread(target=resource_sampler,args=(proc.pid,folder/"memory.jsonl",stop))
    sampler.start()
    try:
        gen = generator()
        qs = json.loads((DIR/"questions.json").read_text(encoding="utf-8"))
        from random import Random
        ids = sorted(k for k in qs if not k.startswith("H-"))
        if panel=="primary":
            ids = sorted(set(qs)-set(ids))+ids
        Random(4601 if panel=="primary" else 4602).shuffle(ids)
        with (folder/"outputs.jsonl").open("x", encoding="utf-8") as f:
            for k in ids:
                start=time.time()
                graph, reasons=text_only(gen,qs[k])
                f.write(json.dumps(dict(id=k,start=start,end=time.time(),graph=graph,reasons=reasons),
                                   ensure_ascii=False)+"\n")
    finally:
        stop.set()
        sampler.join()


def tally(records):
    metrics = {}
    for key in next(iter(records.values()))["metrics"]:
        metrics[key] = [sum(v) for v in zip(*(r["metrics"][key] for r in records.values()))]
    return dict(n=len(records), exact=sum(r["exact"] for r in records.values()),
                accepted=sum(r["accepted"] for r in records.values()), wrong=sum(r["wrong"] for r in records.values()),
                all_base=sum(all(r["fields"].values()) for r in records.values()),
                fields={f:sum(r["fields"].get(f,False) for r in records.values()) for f in FIELDS},
                metrics=metrics)


def readlines(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines()]


def score(stand, verify=False):
    gen = generator()
    cases = {c["id"]:c for c in inputs.rows()}
    cases.update({"H-"+c["id"]:c for c in inputs.HISTORY()})
    result, totals = {}, {}
    def saved(name):
        return json.loads(gzip.decompress((DIR/(name+".json.gz")).read_bytes()))
    archive = saved("records") if verify else {}
    for arm in ("baseline","qwen","nemotron"):
        group = {}
        for panel in ("primary","repeat"):
            tag = arm+"-"+panel
            folder = stand/"runs"/tag
            if not verify:
                archive[tag] = dict(data=readlines(folder/"outputs.jsonl"),
                                    memory=readlines(folder/"memory.jsonl"))
            data = archive[tag]["data"]
            expected = {k for k in cases if panel=="primary" or not k.startswith("H-")}
            assert len(data)==len(expected) and {r["id"] for r in data}==expected
            memory = archive[tag]["memory"]
            sub = {}
            elapsed = []
            for r in data:
                k = r["id"]
                observed_base = None
                if arm=="baseline":
                    g, reasons = r["graph"], r["reasons"]
                else:
                    try:
                        obj = json.loads(r["output"], object_pairs_hook=unique_keys)
                        if isinstance(obj, dict) and isinstance(obj.get("base"), dict):
                            observed_base = obj["base"]
                    except (ValueError,TypeError):
                        pass
                    try:
                        if r["finish"] != "stop":
                            raise ValueError("truncated")
                        g = decode(cases[k]["q"],r["output"])
                        reasons = gate(gen,cases[k]["q"],g)
                    except (ValueError,TypeError) as error:
                        g,reasons=None,["invalid: "+str(error)]
                sub[k] = assess(cases[k],g,reasons,observed_base)
                elapsed.append(r["end"]-r["start"])
            group[panel] = sub
            totals[tag] = dict(
                latency_median_s=statistics.median(elapsed),
                latency_p95_s=sorted(elapsed)[(95*len(elapsed)+99)//100-1],
                sampled_rss_mib=max(m[1] for m in memory)/2**20,device_used_mib=max(m[2] for m in memory),
                **{name:tally(rs) for name,rs in (
                    ("positive",{k:r for k,r in sub.items() if k[0] in "CS"}),
                    ("negative",{k:r for k,r in sub.items() if k[0]=="N"}),
                    ("history",{k:r for k,r in sub.items() if k.startswith("H-")})) if rs})
            for accepted in (False,True):
                pairs = [f"C{i:02}" for i in range(1,13) if all(sub[f"C{i:02}{s}"]["exact"] and
                        (not accepted or sub[f"C{i:02}{s}"]["accepted"]) for s in "ab")]
                totals[tag]["accepted_pairs" if accepted else "exact_pairs"] = pairs
        rep = group["repeat"]
        def signature(item):
            g=item["graph"]
            return (g["base"],sm.signatures(g,True),g["status"]) if g else None
        totals[arm+"-stability"] = dict(n=len(rep),same_graph=sum(
            signature(v)==signature(group["primary"][k]) and v["graph"] is not None for k,v in rep.items()),
            same_decision=sum(v["accepted"]==group["primary"][k]["accepted"] for k,v in rep.items()))
        result[arm]=group
    baseline_first = result["baseline"]["primary"]
    for arm in ("qwen","nemotron"):
        first = result[arm]["primary"]
        keys = [k for k in first if k[0] in "CS"]
        wins = [k for k in keys if first[k]["exact"] and not baseline_first[k]["exact"]]
        losses = [k for k in keys if not first[k]["exact"] and baseline_first[k]["exact"]]
        totals[arm+"-vs-baseline"] = dict(wins=sorted(wins), losses=sorted(losses), delta=len(wins)-len(losses))
    if verify:
        assert saved("scores")==result
        assert json.loads((DIR/"summary.json").read_text(encoding="utf-8"))==totals
        return
    for name,obj in (("records",archive),("scores",result)):
        (DIR/(name+".json.gz")).write_bytes(gzip.compress(json.dumps(obj,ensure_ascii=False,
            separators=(",",":")).encode(),mtime=0))
    inputs.write("summary.json",totals)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand",type=Path)
    cli.add_argument("step",choices=("primary","repeat","score","verify"))
    a=cli.parse_args()
    if a.step in ("score","verify"):
        score(a.stand, a.step=="verify")
    else:
        baseline(a.stand,a.step)
