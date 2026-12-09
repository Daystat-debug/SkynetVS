"""Historical questions and public development checks only."""
import argparse
from collections import Counter
from contextlib import ExitStack
import gzip
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chains
from regress import ROOT, old, archive, equal, damage


def lesson(ident, phrases, previous=None, forms=("метку",), scope=("arithmetic",)):
    entry = dict(forms=list(forms), scope=list(scope), head="entity",
                 explanation="Последовательно: " + ", затем ".join(phrases) + ".")
    return [dict(id=ident, step="ask"), dict(id=ident, step="explain", entry=entry),
            dict(id=ident, step="confirm", replaces=previous)]


def historical():
    p = ROOT/"docs/maintenance/core_41"
    events = json.loads(gzip.decompress((p/"journal.json.gz").read_bytes()))
    new = lesson("open-text", ["нижний регистр","сжать пробельные серии"],
                 forms=["очищенный текст","подготовленную строку"], scope=["hotword","command"])
    # These are the natural questions. No annotation, hint, rubric or address is delivered.
    questions = {
        "C15":"Как в разборе распоряжений перед склейкой преобразуют левый текст в очищенный текст?",
        "C23":"В детекторе обращения как нормализуют речевую строку и какой очищенный текст пойдёт на проверку префикса?",
        "C24":"При проверке эха в модуле обращения как из речевой строки получают подготовленную строку для сравнения с репликами?",
    }
    src = chains.base.relations.core.Snapshot()
    # Expected Git spans are test oracles only. They are never supplied to apply().
    fragments = "modules/command_fragments.py"
    hotword = "modules/hotword_utils.py"
    evidence = {
        "C15": {fragments: [(5,5), (24,24), (31,31), (40,40)], hotword: [(9,9), (10,10)]},
        "C23": {hotword: [(9,9), (10,10), (22,22), (38,38), (47,47)]},
        "C24": {hotword: [(9,9), (10,10), (90,90), (92,92), (98,98), (99,99),
                          (104,108), (105,105), (106,106), (107,107), (110,110)]},
    }
    results = {}
    for key, q in questions.items():
        absent = chains.apply(src, events, q)
        equal(absent, dict(state="insufficient",reason="no_unique_confirmed_transformation"), key)
        augmented = chains.apply(src, events+new, q)
        equal(augmented["state"], "answered", key+str(augmented.get("reason")))
        fact = augmented["public"]["application_fact"]
        expected = [chains.calls.with_url(src, src.span(path, lo, hi)["ref"], path, lo, hi)
                    for path, spans in evidence[key].items() for lo, hi in spans]
        equal(fact["refs"], expected, key+" public evidence")
        equal(fact["role"], {"C15":"join.0","C23":"prefix.receiver","C24":"membership.needle"}[key], key)
        assert fact["premises"] and "типе str" in fact["text"]
        results[key] = dict(question=q, original=absent, augmented=augmented)
    return dict(commit=src.commit, manifest=dict(src.manifest), events=events, appended=new, cases=results)


def shared_path(history):
    task = json.loads((old.ARCHIVE/"c06-input.json").read_bytes())
    calls = (chains.build, chains.discover, chains.examine, chains.Graph.origin, chains.positions,
             chains.verify_links, chains.admit)
    watched = {f.__code__:f.__qualname__ for f in calls}
    audit = {}
    with ExitStack() as stack:
        for name in ("apply", "census", "admit"):
            stack.enter_context(patch.object(chains.base, name, side_effect=AssertionError("old full path called")))
        for label, events, question in (("integer", task["events"],task["question"]),
                ("text", history["events"]+history["appended"],history["cases"]["C15"]["question"])):
            count = Counter()
            def trace(frame, event, arg):
                if event == "call" and frame.f_code in watched:
                    count[watched[frame.f_code]] += 1
            previous = sys.getprofile()
            sys.setprofile(trace)
            try:
                record = chains.apply(chains.base.relations.core.Snapshot(), events, question)
            finally:
                sys.setprofile(previous)
            equal(record["state"], "answered", label)
            equal(sorted(count), sorted(watched.values()), label)
            audit[label] = dict(count)
    return audit


PREFIX = """def inspect(x, y):
    a = x.lower()
    b = x.upper()
    if a.startswith('a'):
        return 1
    if b.startswith('a'):
        return 2
    return 0
"""
Q = "В модуле arithmetic как из первого текста получают метку на проверку префикса?"


def checks(stand):
    sources, rows = {}, {}
    lower = lesson("v1", ["нижний регистр"])
    def case(name, *, source=PREFIX, q=Q, events=None, knowledge=True, policy="conditional",
             selected=None, reason=None, competitor=None):
        log = lower if events is None else events
        src = old.fixture(stand, source)
        sources[src.commit] = source
        record = chains.apply(src, log, q, knowledge, policy)
        rows[name] = dict(commit=src.commit, question=q, events=log, type_policy=policy,
                          knowledge=knowledge, record=record)
        c = record.get("application", {})
        if selected is not None:
            equal(record["state"], "answered",name+str(record.get("reason")))
            equal(c["selected"][2],selected,name)
            if policy == "proved":
                equal(record["public"]["application_fact"]["premises"], [],name)
        else:
            equal(record.get("reason"),reason,name)
            assert "public" not in record
        if competitor:
            assert any(r.get("reason") == competitor or any(d["rule"] == competitor for d in r["differences"])
                       for r in c["candidates"]), name
        return src, record
    src, before = case("confirmed_lower", selected=2, competitor="text_counterexample")
    case("matching_use_context", q=Q.replace("В модуле", "При проверке префикса в модуле"), selected=2)
    case("conflicting_use_context", q=Q.replace("В модуле", "При склейке в модуле"),
         reason="unbound_action_qualifier")
    _, after = case("confirmed_revision",events=lower+lesson("v2", ["верхний регистр"], "v1"),selected=3)
    assert before["application"]["selected"] != after["application"]["selected"]
    mutations = damage(src, lower, Q, before, "text")
    case("same_mapping_distinct_origins",source=PREFIX.replace("x.upper()", "y.lower()"),
         selected=2,competitor="distinct_formal_slot")
    case("keyword_only_is_not_second_positional",
         source=PREFIX.replace("inspect(x, y)", "inspect(x, *, y)").replace("x.upper()", "y.lower()"),
         q=Q.replace("первого текста", "второго текста"),reason="no_match_in_scope",competitor="distinct_formal_slot")
    case("two_matching_uses",source=PREFIX.replace("x.upper()", "x.lower()"),reason="ambiguous")
    case("opaque_producer",source=PREFIX.replace("x.upper()", "foreign(x)"),
         reason="unresolved_competitor",competitor="unresolved_direct_call")
    case("unsupported_use",source=PREFIX.replace("b.startswith('a')","b.startswith('a', 1)"),
         reason="unresolved_competitor",competitor="prefix_call_open")
    case("no_confirmation",events=lower[:2],reason="no_unique_confirmed_transformation")
    case("no_text_laws",knowledge=False,reason="text_foundation_unavailable")
    case("annotation_only",source=PREFIX.replace("inspect(x,", "inspect(x: str,"),
         policy="proved",reason="unresolved_competitor",competitor="exact_str_unproved")
    guarded = PREFIX.replace("    a =", "    if type(x) is not str:\n        return 0\n    a =")
    _, checked = case("proved_runtime_type",source=guarded,policy="proved",selected=4)
    refs = checked["public"]["application_fact"]["refs"]
    equal([(r["start"], r["end"]) for r in refs], [(1,1), (2,3), (4,4), (6,6)], "runtime type evidence")

    delete = "удалить везде знак «,»"
    collapse = "сжать пробельные серии"
    order = PREFIX.replace("x.lower()", '''" ".join(x.replace(",", "").split())''').replace(
        "x.upper()", '''" ".join(x.split()).replace(",", "")''')
    _, a = case("delete_then_collapse",source=order,events=lesson("one",[delete,collapse]),
                selected=2,competitor="text_counterexample")
    _, b = case("collapse_then_delete",source=order,events=lesson("one",[delete,collapse])+lesson(
        "two",[collapse,delete],"one"),selected=3)
    assert a["application"]["snapshot"] == b["application"]["snapshot"]
    trimmed = PREFIX.replace("x.lower()", '''" ".join(x.strip().split())''')
    case("equivalent_strip_before_collapse",source=trimmed,events=lesson("one",[collapse]),selected=2)
    case("equivalence_without_registered_law",source=PREFIX.replace("x.upper()", "x.lower().lower()"),
         reason="unresolved_competitor",competitor="text_equivalence_open")
    case("casefold_is_distinct",source=PREFIX.replace("x.upper()", "x.casefold()"),selected=2,
         competitor="text_counterexample")
    case("preserve_comma",source=PREFIX.replace("x.upper()", 'x.lower().replace(",", "")'),
         events=lesson("one",["нижний регистр","сохранить знак «,»"]),selected=2,competitor="text_counterexample")
    joined = """def combine(x, y):
    a = x.upper().replace(",", "")
    return f"{a} {a}"
"""
    combo = lesson("combo",["верхний регистр",delete])
    for pos, role in (("первой","join.0"),("второй","join.1")):
        q = Q.replace("на проверку префикса", f"для {pos} позиции склейки")
        _, rec = case("combination_"+role, source=joined, q=q, events=combo,selected=2)
        equal(rec["public"]["application_fact"]["role"],role,role)
    case("combination_prefix",source=PREFIX.replace("x.lower()", 'x.upper().replace(",", "")'),
         events=combo, selected=2)
    history = historical()
    return dict(sources=sources, cases=rows, mutations=mutations, historical=history, shared_path=shared_path(history))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    stand = args.stand.resolve()
    if Path("D:/SkynetVS-Lab").resolve() not in stand.parents:
        parser.error("dedicated stand required")
    (stand/"tmp").mkdir(exist_ok=True,parents=True)
    os.environ.update(dict(TEMP=str(stand/"tmp"), TMP=str(stand/"tmp"), TMPDIR=str(stand/"tmp")))
    archive("text.json.gz", checks(stand), stand, args.verify)
