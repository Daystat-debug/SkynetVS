"""Core 0.41. Build preregistered rubrics, acquire, replay and grade independently."""
import argparse
import ast
from functools import lru_cache
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skynet_concept_acquisition as lab

prior = lab.prior
old = prior.old
DIR = old.DIR.parent / "core_41"
ARMS = ("frozen", "memory", "batch", "sequential")
GRID = (0, 0.25, 0.60, None)


def lines(name):
    for line in (DIR / (name + ".txt")).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            yield line.split("|")


def read(path):
    if path.suffix == ".gz":
        return json.loads(gzip.decompress(path.read_bytes()))
    return old.load(path)


def dialogues():
    for ident, decision, prev, scope, head, value, forms, definition, sample in lines("dialogues"):
        example = lab.annotated(sample)
        forms = forms.split("/")
        assert any(v == value and q in forms for v, q in example["hint"].values())
        assert head in ("entity", "domain") and decision in ("confirm", "propose")
        entry = dict(scope=scope.split(","), head=head, value=value, forms=forms,
                     explanation=definition, example=example, speaker="controlled instructor")
        yield ident, decision, None if prev == "-" else prev, entry


def panel(name):
    prefix = "C" if name=="control" else "K"
    return [dict(id=prefix + f"{i:02}", group=group, op=op, **lab.annotated(sample))
            for i, (group, op, sample) in enumerate(lines(name), 1)]


def bounds(domain, cue, obj, conditional):
    return dict(condition=["reached", domain], boundary=["point", domain],
                direction=["conditional" if conditional else "compute", cue],
                object=["branch" if conditional else "value", obj],
                effect=["consequence" if conditional else "expression", cue])


def rubric(row, kind):
    node = row.node
    if kind == "conditional":
        expr = node.test
        stmt = node.body[0]
        dest = ast.unparse(stmt)
        effect = stmt.exc if isinstance(stmt, ast.Raise) else stmt.value
        pins = [expr.lineno, stmt.lineno]
        expressions = [ast.unparse(expr), ast.unparse(effect)]
    else:
        expr = node.value
        dest = ast.unparse(node.targets[0]) if isinstance(node, ast.Assign) else "return " + row.fn.node.name
        pins = [node.lineno, expr.lineno]
        expressions = [ast.unparse(expr)]
    return dict(binding=dict(subject=row.subject, kind=kind, projection="branch" if kind=="conditional" else "value",
                             source=ast.unparse(expr), target=dest),
                facts=[dict(pins=[[row.fn.path, line] for line in pins], expr=expressions)])


def prepare():
    runner = prior.Runner()
    catalog = {Path(p).stem + "@" + str(line): row for (p, _, line), row in runner.rows.items()}
    retention = []
    original = read(old.DIR / "scores.json.gz")
    rubrics, forms = old.read("rubrics"), old.read("boundaries")
    for row in old.read("final"):
        i = row["id"]
        if original[i]["204/composed"]["semantic"].get("full") and len(retention) < 24:
            retention.append(dict(**row, group="retention", form=forms[i], **rubrics[i]))
    assert len(retention) == 24
    negatives = iter(("аудиосервисе/получают/состояние", "таймере/даёт/профиль круга",
                      "погодный модуль/получает/зенитный ключ", "парсере длительности/проверка/исход ветви",
                      "таймере/получают/момент запуска", "погодном модуле/проверка/исход ветви",
                      "звуковой сервис/получает/результат", "аудиосервисе/условие/исход ветви",
                      "аудиосервисе/получают/состояние", "Звуковой сервис/извлекает/значение",
                      "погодном модуле/получают/страну пункта", "аудиомодуле/проверка/исход ветви"))
    cases = panel("control")
    stages = list(dialogues())
    vocabulary = {tag for counts in prior.frozen().bank["entries"].values() for tag in counts}
    new = {r["value"] for _, d, _, r in stages if d == "confirm" and r["head"]+"/"+r["value"] not in vocabulary}
    assert len(new) >= 8
    learning = old.examples(4) + [r["example"] for _, _, _, r in stages]
    train_tuples = {old.meanings(r["hint"]) for r in learning}
    teach_tuples = {old.meanings(r["example"]["hint"]) for _, _, _, r in stages}
    archive_ops = {tuple(v["op"]) for k,v in old.read("design").items() if k.startswith("T")}
    historical_questions = {x["q"].casefold() for path, names in (
        (old.DIR, ("train","calibration","final")), (prior.DIR,("train","cal","pilot","final")))
        for name in names for x in read(path/(name+".json"))}
    calibration = panel("calibration")
    assert len({c["q"].casefold() for c in cases+calibration}) == len(cases+calibration)
    assert not {c["q"].casefold() for c in cases+calibration} & (historical_questions | {r["q"].casefold() for r in learning})
    assert not {c["op"] for c in cases if c["hint"]} & {c["op"] for c in calibration}
    for c in cases:
        h = c["hint"]
        if h:
            row = catalog[c["op"]]
            c["quotes"] = {f:[v[1]] for f,v in h.items()}
            c["proof"] = rubric(row, h["kind"][0])
            c["form"] = bounds(h["domain"][1], h["kind"][1], h["target"][1], h["kind"][0]=="conditional")
            c["new_to_dialogues"] = old.meanings(h) not in teach_tuples
            c["new_to_all_training"] = old.meanings(h) not in train_tuples
            c["unseen_039_op"] = tuple(row.subject) not in archive_ops
            assert c["new_to_dialogues"]
            assert bool(set(old.meanings(h)) & new) == (c["group"]=="meaning")
        else:
            d,k,t = next(negatives).split("/")
            c.update(quotes=None, proof=None, form=bounds(d,k,t,k in ("проверка","условие")))
        ob = prior.engine.old.Obligation.from_question(c["q"], c["form"])
        if h:
            prior.engine.Query.read(c["q"], h, ob)
    assert sum(c["group"]=="meaning" for c in cases)==16 and sum(c["group"]=="alias" for c in cases)==8
    assert sum(not c["hint"] for c in cases)==12
    return dict(cases=cases+retention, new_values=sorted(new))


def acquire(folder, record):
    frozen = prior.frozen()
    ledger = lab.Ledger()
    observations = []
    for ident, decision, previous, entry in dialogues():
        sample = entry["example"]
        term = next(q for v,q in sample["hint"].values() if v==entry["value"] and q in entry["forms"])
        def observation():
            return dict(term=term, senses=ledger.senses(term), answer=lab.Reader(
                ledger, "sequential", frozen).predict(sample["q"], 0))
        before = observation()
        ledger.apply(dict(id=ident, step="ask", q=sample["q"], term=term,
                          request="clarify meaning" if not before["senses"] else "check agreement",
                          prediction=before["answer"], status="unconfirmed model output"))
        ledger.apply(dict(id=ident, step="explain", entry=entry, status="hypothesis"))
        tentative = observation()
        if decision == "confirm":
            ledger.apply(dict(id=ident, step="confirm", speaker="controlled instructor",
                              replaces=previous, status="confirmed knowledge"))
        observations.append(dict(id=ident, before=before, proposed=tentative, after=observation()))
    assert ledger.senses("паспорт канала") == [("entity","binding")]
    assert len(ledger.senses("отметка выхода","audio")) == 2 and not ledger.senses("шкала отклика")
    old.save(folder,"journal.json.gz",ledger.log,record)
    old.save(folder,"acquisition.json.gz",observations,record)
    samples = old.examples(4) + ledger.examples()
    bank = lab.relation.phrasebank(samples)
    model = dict(bank=bank, weights=lab.relation.train(samples,bank))
    old.save(folder,"batch.json.gz",model,record)
    cal = panel("calibration")
    calibration = {}
    for arm in ARMS:
        reader = lab.Reader(ledger,arm,frozen,model)
        grid = (0.60,) if arm=="frozen" else GRID
        trials = []
        for cut in grid:
            calls = [reader.predict(c["q"],cut) for c in cal]
            right = sum(h==c["hint"] and h is not None for h,c in zip(calls,cal))
            wrong = sum(h is not None for h in calls)-right
            trials.append(dict(cut=cut, right=right, wrong=wrong, utility=right-2*wrong,
                               predictions={c["id"]:h for c,h in zip(cal,calls)}))
        best = max(trials,key=lambda t:(t["utility"],t["cut"] if t["cut"] is not None else float("inf")))
        calibration[arm] = dict(cut=best["cut"],trials=trials)
    old.save(folder,"calibrated.json.gz",calibration,record)


def restart(folder, record):
    """Run separately after fitting. Recompute calibration and probe each revision."""
    events = read(folder/"journal.json.gz")
    ledger = lab.Ledger()
    frozen = prior.frozen()
    probes = {
        "revision":"В аудиомодуле какой код устройства получают из паспорта канала для списка?",
        "conflict":"В аудиосервисе что получают по полю отметка выхода для стенда?",
        "pending":"В аудиомодуле как получают число по параметру шкала отклика?",
    }
    terms = dict(revision="паспорта канала", conflict="отметка выхода", pending="шкала отклика")
    checks = []
    for event in events:
        ledger.apply(event)
        if event["id"] in {"D09","D10","D14","D15","D16"}:
            reader = lab.Reader(ledger,"sequential",frozen)
            checks.append(dict(id=event["id"],step=event["step"], probes={
                k:dict(q=q,senses=ledger.senses(terms[k],"audio"),hint=reader.predict(q,0))
                for k,q in probes.items()}))
    expected = read(folder/"calibrated.json.gz")
    batch = read(folder/"batch.json.gz")
    count = 0
    for arm in ARMS:
        reader = lab.Reader(ledger,arm,frozen,batch)
        for trial in expected[arm]["trials"]:
            for case in panel("calibration"):
                assert reader.predict(case["q"],trial["cut"]) == trial["predictions"][case["id"]]
                count += 1
    old.save(folder,"restart.json.gz",dict(probes=checks,reproduced=count),record)


def evaluate(folder, record):
    ledger = lab.Ledger(read(folder/"journal.json.gz"))
    frozen = prior.frozen()
    batch = read(folder/"batch.json.gz")
    calibrated = read(folder/"calibrated.json.gz")
    readers = {arm:lab.Reader(ledger,arm,frozen,batch) for arm in ARMS}
    runner = prior.Runner()
    raw, traces = {}, {}
    for case in read(DIR/"design.json")["cases"]:
        ident = case["id"]
        raw[ident], traces[ident] = {}, []
        for arm, reader in readers.items():
            hint = reader.predict(case["q"],calibrated[arm]["cut"])
            if arm=="frozen" and case["group"]=="retention":
                assert hint == read_reference()[ident]["204/composed"]["hint"]
            sem = old.semantic(hint,case["hint"],case)
            out = runner.run(case,hint,"directed")
            if out not in traces[ident]:
                traces[ident].append(out)
            raw[ident][arm] = dict(hint=hint,semantic=sem, proof=prior.base.grade(out,case["proof"]),
                                   trace=traces[ident].index(out))
    old.save(folder,"scores.json.gz",raw,record)
    old.save(folder,"proofs.json.gz",traces,record)


@lru_cache(maxsize=1)
def read_reference():
    return read(old.DIR/"scores.json.gz")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step", choices=("design","acquire","restart","evaluate"))
    cli.add_argument("action", choices=("record","verify"))
    cli.add_argument("folder", type=Path)
    args = cli.parse_args()
    record = args.action=="record"
    if args.step=="design":
        old.save(args.folder,"design.json",prepare(),record)
    elif args.step=="acquire":
        acquire(args.folder,record)
    elif args.step=="restart":
        restart(args.folder,record)
    else:
        evaluate(args.folder,record)
