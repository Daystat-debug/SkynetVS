"""Reproduce the controlled interventions, then the untouched text-only contest."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_linked_obligations as lab
import skynet_competing_structures as model

DIR = lab.DIR.parent / "core_45"
MODES = ("text", "base", "spans", "values")
ARMS = ("core44", "independent", "joint")


def control():
    rows = [lab.annotated(*line.split("|")) for line in (DIR / "control.txt").read_text(
        encoding="utf-8").splitlines() if line]
    assert len({c["id"] for c in rows}) == len(rows) == 60
    alternatives = {"S02": {"target": ["карточке"]}, "S23": {"kind": ["получают"]}}
    for row in rows:
        row["quotes"] = {f: [row["base"][f][1], *extra]
                         for f, extra in alternatives.get(row["id"], {}).items()}
        assert all(s in row["q"] for quotes in row["quotes"].values() for s in quotes)
    return rows


def previous():
    rows = lab.panel("pairs") + lab.panel("single") + lab.panel("negative")
    # Accepted 0.44 erratum. Add the separate answer format to the frequency limitation.
    c = next(c for c in rows if c["id"] == "P12a")
    quote = "формулу"
    c["nodes"].insert(0, lab.sm.node("answer", "format", "formula", quote, c["q"].index(quote)))
    return rows


def skeleton(c, vocabulary):
    txt = c["q"].casefold()
    holes = [model.span(n) for n in c["nodes"]]
    for m in vocabulary.finditer(txt):
        holes.append(m.span())
    for a, b in reversed(model.keep_spans(sorted(holes, key=lambda sp: (sp[0]-sp[1], sp)))):
        txt = txt[:a] + " @ " + txt[b:]
    return " ".join(re.findall(r"[\w@]+", txt))


def audit(data):
    ids = {c["id"]: c for c in data}
    for i in range(1, 13):
        a,b = [lab.gold(ids[f"C{i:02}{side}"]) for side in "ab"]
        assert lab.roots(a) == lab.roots(b)
        assert lab.sm.signatures(a, False) != lab.sm.signatures(b, False)
    assert all((lab.gold(c)["status"] == "partial") == c["id"].startswith("N") for c in data)
    ins = lab.inspector()
    lex = sorted(set(ins.frozen.bank["entries"]) | ins.forms, key=lambda s: (-len(s),s))
    vocab = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(s) for s in lex) + r")(?!\w)")
    train = lab.panel("train")
    trained_bases = lab.sm.prior.acquisition.old.examples(4)
    previous_rows = previous() + lab.history()
    reference = train + previous_rows + [dict(q=c["q"], nodes=[]) for c in trained_bases]
    reference.extend(dict(q=c["q"], nodes=[]) for c in ins.ledger.examples())
    checks = {skeleton(c, vocab) for c in reference}
    assert not {skeleton(c, vocab) for c in data} & checks
    assert len({c["q"].casefold() for c in data + previous_rows}) == len(data + previous_rows)
    assert all(len(c["base"]) == 4 for c in data)
    return dict(control=len(data), training_graphs=len(train), inherited_base_examples=len(trained_bases),
                historical=len(previous_rows), repeated_masked_templates=0)


def inspect_pool(pool, lexical, trace, gen, c):
    target = lab.gold(c)
    grades = [lab.grade(h["graph"], target, c) for h in pool]
    assessment = {}
    for arm in ARMS[1:]:
        choice = gen.choose(pool, arm, trace, lexical)
        selected = grades[choice["top"][0]]
        assessment[arm] = dict(**choice, base=selected["base"], exact=selected["full"],
            in_five=any(grades[i]["full"] for i in choice["top"]),
            correct=choice["accepted"] and selected["full"],
            wrong=choice["accepted"] and not selected["full"])
    return assessment, [i for i, g in enumerate(grades) if g["full"]]


def run(gen, rows, modes, detailed):
    out = {}
    for c in rows:
        q = c["q"]
        proposed, domain = gen.p.ins.decode(q)
        raw = proposed["hint"] if proposed else {}
        base_graph = lab.sm.graph(q, raw, [])
        record = dict(q=q, original=proposed, domain=domain, raw_base_correct=lab.grade(
            base_graph, lab.gold(c), c)["base"], modes={})
        for mode in modes:
            hints = {}
            if mode != "text":
                hints["base_hint"] = c["base"]
            if mode in ("spans", "values"):
                hints["span_hint"] = [model.span(n) for n in c["nodes"]]
            if mode == "values":
                hints["value_hint"] = {model.span(n): n["value"] for n in c["nodes"]}
            pool, trace, lexical = gen.generate(q, raw, domain, **hints)
            arms, hits = inspect_pool(pool, lexical, trace, gen, c)
            item = dict(exact_indices=hits, size=len(pool), arms=arms)
            if detailed:
                item.update(pool=pool, evidence=trace)
            record["modes"][mode] = item
        if "text" in modes:
            old = gen.p.decode(q, raw, domain, "linked")
            grade = lab.grade(old, lab.gold(c), c)
            record["core44"] = dict(graph=old, base=grade["base"], accepted=grade["accepted"],
                wrong=grade["wrong_accepted"], correct=grade["correct_accepted"],
                exact=grade["full"], in_five=grade["full"])
        out[c["id"]] = record
    return out


def decision(row, arm, mode):
    if arm == "core44":
        return row[arm]
    return row["modes"][mode]["arms"][arm]


def totals(records, mode):
    out = {}
    for arm in ARMS if mode == "text" else ARMS[1:]:
        group = [decision(r, arm, mode) for r in records.values()]
        counts = {k:sum(item[k] for item in group) for k in ("base","in_five","exact","accepted","correct","wrong")}
        counts["pair_both"] = sum(decision(r,arm,mode)["correct"] and decision(records[k[:-1]+"b"],arm,mode)["correct"]
                                  for k,r in records.items() if k.endswith("a") and k[:-1]+"b" in records)
        out[arm] = counts
    out["anywhere"] = sum(bool(r["modes"][mode]["exact_indices"]) for r in records.values())
    out["n"] = len(records)
    return out


def groups(records):
    return {group: {k:r for k,r in records.items() if k.startswith("N") == negative}
            for group,negative in (("positive",False), ("negative",True))}


def loss_record(row, diagnostic):
    modes = {**row["modes"], **diagnostic["modes"]}
    # Interventions need not be monotone under a cap. Keep the four-bit trace.
    present = {m: bool(modes[m]["exact_indices"]) for m in MODES}
    top = modes["text"]["arms"]["joint"]
    if present["text"]:
        label = ("accepted" if top["correct"] else "acceptance" if top["exact"]
                 else "ranking" if top["in_five"] else "outside_five")
    else:
        label = next((name for m,name in zip(MODES[1:], ("base_recognition", "span_recognition", "value_recognition"))
                      if present[m]), "links_or_bounded_generation")
    return dict(pool_presence=present, first_recovery_or_loss=label)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step", choices=("design","diagnostic","ceiling","final"))
    cli.add_argument("action", choices=("record","verify"))
    cli.add_argument("folder", type=Path, nargs="?", default=DIR)
    args = cli.parse_args()
    save = lambda name,obj: lab.save(args.folder,name,obj,args.action == "record")
    if args.step == "design":
        save("design.json", audit(control()))
        save("compatibility.json", model.train_counts(lab.panel("train")))
        return
    gen = model.Generator(lab.sm.Parser(lab.inspector(), lab.read(lab.DIR/"model.json.gz")),
                          lab.read(args.folder/"compatibility.json"))
    if args.step == "diagnostic":
        data = run(gen, previous(), MODES, False)
        save("diagnostic44.json.gz", data)
        save("diagnostic44_summary.json", {split: {m:totals(sub,m) for m in MODES}
             for split,sub in groups(data).items()})
    elif args.step == "ceiling":
        data = run(gen, control(), MODES[1:], False)
        save("interventions.json.gz", data)
        save("ceilings.json", {split:{m:totals(sub,m) for m in MODES[1:]}
             for split,sub in groups(data).items()})
    else:
        diagnostic = lab.read(args.folder / "interventions.json.gz")
        historic_diag = lab.read(args.folder / "diagnostic44_summary.json")
        assert historic_diag["positive"]["text"]["n"] == 48
        data = run(gen, control(), ("text",), True)
        history = run(gen, lab.history(), ("text",), True)
        losses = {k:loss_record(r,diagnostic[k]) for k,r in data.items()}
        summary = {k:totals(sub,"text") for k,sub in groups(data).items()}
        summary["history"] = totals(history,"text")
        summary["history"]["raw_base"] = sum(r["raw_base_correct"] for r in history.values())
        summary["positive_loss"] = dict(Counter(v["first_recovery_or_loss"] for k,v in losses.items()
                                                if not k.startswith("N")))
        save("proposals.json.gz", data)
        save("history.json.gz", history)
        save("losses.json", losses)
        save("summary.json", summary)


if __name__ == "__main__":
    main()
