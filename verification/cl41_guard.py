"""CL4.1 sealed review. Carry witnessed failures of search alternatives into inference."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cl4_dialogue import facts, observe
from cl4_expand import acquire
from cl4_guard import key, review as original_review
from cl4_language import serve
from cognitive_core import digest


def replay(row, mode):
    """Check the entire session, including question order, tickets and trial trees."""
    session = row["session"]
    # Presence of probe enables CL4 search. No future teacher data is available.
    lesson = {"text": session["source"]["quote"], "probe": []}
    for turn in session["history"]:
        lesson[turn["question"]["kind"]] = turn["reply"]["value"]
    rebuilt = acquire(session["event"], lesson, mode)
    if digest(rebuilt) != row["pin"] or digest(session) != row["pin"]:
        raise ValueError("session replay failed")


def witnesses(book):
    # This map lives for one strategy in one course. An observation can outlive
    # withdrawal of the lesson which proposed a replacement.
    found = {}
    for row in book:
        session = row["session"]
        trials = session.get("search", {}).get("trials", [])
        if not trials:
            continue
        for turn in session["history"]:
            question = turn["question"]
            if question["kind"] not in ("negative", "probe"):
                continue
            sample = facts(turn["reply"]["value"])
            for index, trial in enumerate(trials):
                tree = trial["tree"]
                match = observe(tree, sample, False)
                # Independent of the other candidates, selection and approval.
                # A zero is unknown. A minus contradicts a premise, not the rule.
                if match and set(match["tests"]) == {1}:
                    found.setdefault(key(tree), []).append(
                        dict(lesson=row["pin"], ticket=question["ticket"], trial=index, **match))
    return found


def review(request):
    book, questions = request["book"], request["questions"]
    for row in book:
        replay(row, request["mode"])
    proofs = witnesses(book)
    blocked = {}
    for i, row in enumerate(book):
        session = row["session"]
        if session["usable"] and session["tree"]["body"]:
            evidence = proofs.get(key(session["tree"]))
            if evidence:
                blocked[i] = evidence

    # Reuse the CL4 guard for original hypotheses. Exclude all versions before
    # either inference algorithm runs, then distinguish withdrawal from suspension.
    masked = [dict(q, withdraw=sorted(set(q["withdraw"]).union(blocked))) for q in questions]
    results = original_review(dict(book=book, questions=masked))
    reasons = {book[i]["pin"]: evidence for i, evidence in blocked.items()}
    for q, result in zip(questions, results, strict=True):
        result["revoked"] = [book[i]["pin"] for i in q["withdraw"]]
        result["suspended"] = sorted(set(result["suspended"]).union(reasons))
        if reasons:
            result["alternative_witnesses"] = reasons
    return results


if __name__ == "__main__":
    serve(review)
