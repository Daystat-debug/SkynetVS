"""Open development fixtures only. Oracles are used after apply() returns."""
import copy
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "tools")]
import application as app
from meaning import Undetermined
from skynet_subject_snapshot import Snapshot

ARCHIVE = ROOT / "docs/maintenance/core_51"
QUESTION = "В модуле арифметики: проверка для отсчёта и результат ветви, интервал от 2 до 4?"
C06 = ("В парсере длительности интересует диапазон от двух до четырёх. "
       "Каковы условие для цифры единиц и исход ветви?")
ONES = "Десятичный разряд единиц абсолютного числа."
TENS = "Десятичный разряд десятков абсолютного числа."
SOURCE = """def classify(p, q):
    a = abs(int(p))
    u = a % 10
    v = (a // 10) % 10
    if 2 <= v <= 4:
        return 'upper'
    if 1 < u and 5 > u:
        return 'lower'
    return 'outside'
"""


def lesson(ident, text, replaces=None):
    entry = dict(forms=["отсчёта"], head="entity", scope=["arithmetic"], explanation=text,
                 value="opaque", speaker="open development operator")
    return [dict(id=ident, step="ask"), dict(id=ident, step="explain", entry=entry),
            dict(id=ident, step="confirm", replaces=replaces)]


@contextmanager
def local_objects(repo):
    previous = os.environ.get("GIT_DIR")
    os.environ["GIT_DIR"] = str(repo)
    try:
        yield
    finally:
        if previous is None:
            del os.environ["GIT_DIR"]
        else:
            os.environ["GIT_DIR"] = previous


def fixture(stand, source):
    """Content-addressed, deterministic local Git commit; no reference or checkout updates."""
    repo = stand / "fixture.git"
    if not repo.exists():
        subprocess.run(["git", "init", "--bare", "--object-format=sha1", "-q", str(repo)], check=True)
    env = dict(GIT_AUTHOR_NAME="Lab", GIT_COMMITTER_NAME="Lab", GIT_AUTHOR_EMAIL="lab@localhost",
               GIT_COMMITTER_EMAIL="lab@localhost", GIT_AUTHOR_DATE="2000-01-01T00:00:00Z",
               GIT_COMMITTER_DATE="2000-01-01T00:00:00Z", GIT_DIR=str(repo))
    path = "arithmetic.py"
    with local_objects(repo):
        def git(args, data):
            return subprocess.check_output(["git", "--no-replace-objects", *args], input=data.encode(),
                                           env=os.environ | env).decode().strip()
        oid = git(["hash-object", "-w", "--stdin"], source)
        tree = git(["mktree"], f"100644 blob {oid}\t{path}\n")
        revision = git(["-c", "commit.gpgSign=false", "commit-tree", tree], "Open fixture\n")

        class Fixture(Snapshot):
            commit = expected_commit = revision
            manifest = {path: oid}
            working_tree = True

            def span(self, path, start, end):
                result = super().span(path, start, end)
                result["ref"]["url"] = f"local-git:{self.commit}/{path}#L{start}-L{end}"
                return result
        return Fixture()


def expect(condition, name):
    if not condition:
        raise ValueError("open check failed: " + name)


def run(stand):
    history = json.loads(gzip.decompress((ARCHIVE.parent / "core_41/journal.json.gz").read_bytes()))
    end = next(i for i, e in enumerate(history) if e["id"] == "D03" and e["step"] == "confirm")
    events_in_order = []
    for event in history[:end+1]:
        minimal = dict(id=event["id"], step=event["step"])
        if event["step"] == "explain":
            minimal["entry"] = {key: event["entry"][key] for key in ("forms", "head", "scope", "explanation")}
        elif event["step"] == "confirm":
            minimal["replaces"] = event["replaces"]
        events_in_order.append(minimal)
    src = app.relations.core.Snapshot()
    request = dict(commit=src.commit, manifest=dict(src.manifest), question=C06, events=events_in_order, arithmetic=True)
    historical = app.apply(src, events_in_order, C06)
    gate = historical.get("public", {})
    expect(gate.get("state") == "answered" and gate["results"][0]["fact"] == dict(
        kind="guard", test="2 <= last <= 4", effect="return forms[1]"), "historical consequence")
    results = []
    events = lesson("before", ONES)

    def case(name, *, source=SOURCE, q=QUESTION, log=None, arithmetic=True, effect=None, refusal=None,
             incompatible=None, unresolved=None):
        src = fixture(stand, source)
        record = app.apply(src, events if log is None else log, q, arithmetic)
        certificate = record.get("application", {})
        candidates = certificate.get("candidates", [])
        if effect is not None:
            facts = record.get("public", {}).get("results", [])
            expect(record["state"] == "answered" and len(facts) == 1
                   and facts[0]["fact"]["effect"] == "return " + repr(effect), name)
        else:
            expect(record["state"] == "insufficient" and "public" not in record
                   and record["reason"] == refusal, name)
        if incompatible:
            expect(any(d["rule"] == incompatible for c in candidates for d in c.get("differences", [])), name)
        if unresolved:
            expect(any(c.get("reason") == unresolved for c in candidates), name)
        meaning = record.get("meaning", {})
        results.append(dict(check=name, snapshot=src.commit, question=q, state=record["state"], reason=record.get("reason"),
                            selected=certificate.get("selected"),
                            sense={k: meaning[k] for k in ("event", "explanation", "base", "position", "origin_slot")
                                   if k in meaning},
                            public_facts=[r["fact"] for r in record.get("public", {}).get("results", [])],
                            candidates=[dict(subject=c["subject"], state=c["state"],
                                             reasons=[d["rule"] for d in c.get("differences", [])]
                                             or ([c["reason"]] if "reason" in c else [])) for c in candidates]))
        return src, record

    baseline_src, baseline = case("confirmed_units", effect="lower", incompatible="quantity_counterexample")
    _, revised = case("confirmed_revision", log=events + lesson("after", TENS, "before"), effect="upper")
    expect(baseline["meaning"]["question"] == revised["meaning"]["question"]
           and baseline["application"]["snapshot"] == revised["application"]["snapshot"]
           and baseline["application"]["selected"] != revised["application"]["selected"], "revision identity")
    import tokenize
    from io import StringIO
    names = dict(p="entry", q="extra", a="z", u="t", v="w", classify="dispatch")
    renamed = tokenize.untokenize(t._replace(string=names.get(t.string, t.string))
                                  for t in tokenize.generate_tokens(StringIO(SOURCE).readline))
    case("renamed", source=renamed, effect="lower")
    case("other_interval", source=SOURCE.replace("2 <= v <= 4", "5 <= u <= 7"),
         q=QUESTION.replace("2 до 4", "5 до 7"), effect="upper", incompatible="different_written_integer_constraint")
    case("equivalent_guard", source=SOURCE.replace("1 < u and 5 > u", "4 >= u >= 2"), effect="lower")
    other = SOURCE.replace("(a // 10) % 10", "abs(int(q)) % 10")
    case("two_origins_unspecified", source=other, refusal="ambiguous")
    for word, label in (("первого", "lower"), ("второго", "upper")):
        definition = ONES[:-1] + f" в целом представлении {word} аргумента."
        case("bound_origin_" + label, source=other, log=lesson("S", definition),
             effect=label, incompatible="distinct_formal_slot")
    case("same_origin_two_matches", source=SOURCE.replace("(a // 10) % 10", "a % 10"), refusal="ambiguous")
    case("no_match", q=QUESTION.replace("2 до 4", "6 до 8"), refusal="no_match_in_scope")
    case("outside_digit_domain", q=QUESTION.replace("2 до 4", "12 до 14"), refusal="interval_contains_no_digit")
    case("bounds_differ_only_outside_domain", source=SOURCE.replace("1 < u and 5 > u", "2 <= u <= 12"),
         q=QUESTION.replace("2 до 4", "2 до 9"), refusal="unresolved_competitor",
         unresolved="different_bounds_equivalent_on_digit_domain")
    case("pending", log=events[:2], refusal="no_unique_confirmed_sense")
    case("no_foundation", arithmetic=False, refusal="positional_foundation_unavailable")
    case("opaque_competitor", source=SOURCE.replace("(a // 10) % 10", "external(q)"),
         refusal="unresolved_competitor", unresolved="modulo_not_established")
    case("unsupported_condition_competitor", source=SOURCE.replace("2 <= v <= 4", "external(v)"),
         refusal="unresolved_competitor", unresolved="opaque_predicate")
    case("opaque_origin_in_another_function", source=SOURCE + (
        "\ndef inspect(p):\n    a = external(p)\n    if 2 <= a <= 4:\n        return 0\n"),
         refusal="unresolved_competitor", unresolved="modulo_not_established")
    case("reassigned", source=SOURCE.replace("    if 2", "    u = 3\n    if 2"),
         refusal="unresolved_competitor", unresolved="binding_missing_or_reassigned")
    case("annotation_only", source=SOURCE.replace("p, q", "p: int, q").replace("abs(int(p))", "abs(p)"),
         refusal="unresolved_competitor")
    case("shadowed_builtin", source="int = foreign\n" + SOURCE, refusal="unresolved_competitor")
    case("unattached_condition", q=QUESTION.replace("отсчёта", "отсчёта и другого числа"),
         refusal="no_unique_confirmed_sense")
    case("second_base_and_position", source=SOURCE.replace("(a // 10) % 10", "(a // 16 // 16) % 16"),
         log=lesson("hex", "Шестнадцатеричный разряд номер 2 абсолютного числа."), effect="upper")

    for damage in ("operand", "application_reference", "executor_reference"):
        altered = copy.deepcopy(baseline)
        winner, = [c for c in altered["application"]["candidates"] if c["state"] == "proved"]
        if damage == "operand":
            winner["operands"][0]["syntax"] = "v"
        elif damage == "application_reference":
            winner["steps"][0]["definition"]["ref"]["excerpt_sha256"] = "0" * 64
        else:
            altered["proof"]["claims"][0]["refs"][0]["excerpt_sha256"] = "0" * 64
        try:
            app.admit(baseline_src, events, QUESTION, True, altered)
        except Undetermined as exc:
            results.append(dict(check=damage, state="rejected", reason=str(exc)))
        else:
            raise ValueError("admitted corruption: " + damage)
    return {"c06-input.json": request, "c06.json": historical, "open-results.json": results}


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["record", "verify"])
    parser.add_argument("stand", type=Path)
    args = parser.parse_args()
    stand = args.stand.resolve()
    if not stand.is_relative_to(Path("D:/SkynetVS-Lab").resolve()) or stand == Path("D:/SkynetVS-Lab").resolve():
        parser.error("use a dedicated stand under D:/SkynetVS-Lab")
    temp = stand / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    os.environ.update(dict(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp)))
    for filename, result in run(stand).items():
        if args.action == "record":
            with (stand / filename).open("x", encoding="utf-8", newline="\n") as f:
                json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
                f.write("\n")
        else:
            expect(json.loads((ARCHIVE / filename).read_bytes()) == result, filename)
        print(args.action, filename, len(result) if isinstance(result, list) else result.get("state", "input"))


if __name__ == "__main__":
    main()
