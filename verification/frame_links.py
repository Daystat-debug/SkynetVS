"""Open-only scoring. No language modules, classifier or action imports."""
from collections import Counter
import re


def signature(c):
    return [c["act"],c["operation"],next(iter(c["arguments"].values()),None),
            c["polarity"],c["addressee"],c["question"]]


def normalize(sig,spans,excluded):
    # Compare both systems on the observable span pairs, not on internal graph labels.
    head = spans["head"]
    edges = {(role,ref,spans["value"] if role in {"prep","exclude"} else head)
             for role,ref in spans.items() if role!="head"}
    if "object" in spans and "value" in spans:
        edges.add(("slot",spans["value"],spans["object"]))
    return (head,tuple(sig),excluded),frozenset(edges)


def expected(item):
    words = list(re.finditer(r"\w+",item["text"]))
    def ref(index):
        a,*b = map(int,str(index).split("-"))
        end = b[0] if b else a
        if not 1<=a<=end<=len(words) or len(b)>1:
            raise ValueError("span")
        return words[a-1].start(),words[end-1].end()
    return [normalize(r["sig"],{k:ref(v) for k,v in r["spans"].items()},"exclude" in r["spans"])
            for r in item["readings"]]


def observed(c):
    ev = c["evidence"]
    spans = {"head":tuple(ev["operation"][1:])}
    for key in c["arguments"]:
        spans["value"] = tuple(ev[key][1:])
    obj = tuple(ev["object"][1:])
    if obj not in (spans["head"],spans.get("value")):
        spans["object"] = obj
    if c["polarity"]=="negative":
        spans["neg"] = tuple(ev["polarity"][1:])
    if c["excluded"]:
        spans["exclude"] = tuple(ev["exclusion"][1:])
    for name,key in (("address","address"),("vocative","address"),("subject","address"),
                     ("preposition","prep"),("modal","modal")):
        if name in ev:
            spans[key] = tuple(ev[name][1:])
    return normalize(signature(c),spans,c["excluded"])


def measure(items,rows):
    hits = []
    m = dict(total=len(items),structured=0,available=0,chosen=0,wrong=0,abstained=0,missed=0)
    detail = dict(readings=0,proposed=0,spurious=0,missing=0,grounded=0,
                  chosen_grounded=0,edges={},exact_graphs=0)
    annotated = "readings" in items[0]
    for x in items:
        gold,row = x["gold"],rows[x["id"]]
        structured = gold!=["unknown"]
        options,index = row["candidates"],row["selected"]
        m["structured"] += int(structured)
        m["available"] += int(any(not c["excluded"] and signature(c)==gold[:6] for c in options))
        if index is None:
            hits.append(not structured)
            m["abstained"] += int(not structured)
            m["missed"] += int(structured)
        else:
            answer = row.get("answer") or {}
            hits.append(signature(options[index])+[answer.get("seconds",answer.get("app"))]==gold)
            m["chosen" if hits[-1] else "wrong"] += 1
        if not annotated:
            continue
        target,actual = expected(x),[observed(c) for c in options]
        wanted,got = (Counter(k for k,_ in group) for group in (target,actual))
        detail["readings"] += len(target)
        detail["proposed"] += len(actual)
        detail["spurious"] += sum((got-wanted).values())
        detail["missing"] += sum((wanted-got).values())
        matches = [i for i,pair in enumerate(actual) if pair in target and not options[i]["excluded"]
                   and signature(options[i])==gold[:6]]
        detail["grounded"] += int(bool(matches))
        detail["chosen_grounded"] += int(index in matches and hits[-1])
        true,pred = (set().union(*(edges for _,edges in group)) for group in (target,actual))
        detail["exact_graphs"] += int(pred==true)
        for edge in true|pred:
            counts = detail["edges"].setdefault(edge[0],[0,0,0])
            counts[0 if edge in true and edge in pred else 1 if edge in pred else 2] += 1
    m["exact"] = sum(hits)
    m["pairs"] = sum(a and b for a,b in zip(hits[::2],hits[1::2],strict=True))
    if annotated:
        m.update(detail)
    return m
