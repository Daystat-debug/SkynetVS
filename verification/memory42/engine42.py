"""Sealed CL4.2 worker. Prefix-local admission, then CL4 inference."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from cognitive_core import digest
from cl4_language import serve
from cl4_dialogue import ground, opposite, premises
from cl4_reason import acyclic, prove, role, signature
from functools import lru_cache
from itertools import product
from cl4_static import static
from language42 import acquire, atoms

SAMPLES = ("positive", "negative", "probe")


def train(course, mode, structured=False):
    book = []
    for i, lesson in enumerate(course["lessons"]):
        session = acquire([course["id"], i], lesson, mode, structured)
        row = dict(session=session, pin=digest(session), source=lesson["source"], period=lesson["period"])
        row["version"] = digest(row)
        book.append(row)
    return book


def project(book, structured=False):
    rows = []
    for i, row in enumerate(book):
        s = row["session"]
        if (row["pin"] != digest(s) or s["event"] != [book[0]["session"]["event"][0], i]
                or row["version"] != digest({k: v for k, v in row.items() if k != "version"})):
            raise ValueError("version")
        samples, tickets = {}, {}
        for turn in s["history"]:
            question, reply = turn["question"], turn["reply"]
            kind = question["kind"]
            if kind in SAMPLES:
                samples[kind] = reply["value"] if structured else atoms(reply["value"])
                tickets[kind] = question["ticket"]
        rows.append(dict(pin=row["pin"], version=row["version"], source=row["source"], period=row["period"],
                         tree=s["tree"], usable=s["usable"], samples=samples, tickets=tickets))
    return rows


def interpret(q, structured=False):
    if structured:
        return q
    text = q["query"]
    goal = atoms([text[:-1] if text.endswith("?") else text])
    return dict(q, context=atoms(q["context"]), goal=goal[0] if goal else None)


def counterexample(tree, world):
    """Join witnessed literals, beginning with the contrary outcome.

    No closure or supplementation. Different observations never share a binding.
    Keep the first complete substitution in reply order per rule and ticket.
    """
    if not world or any(opposite(a) in world for a in world):
        return None
    tests = [opposite(tree["head"]), *premises(tree)]

    def bind(j, previous):
        if j == len(tests):
            return previous
        pattern = tests[j]
        for atom in world:
            if atom[:2] != pattern[:2] or len(atom) != len(pattern):
                continue
            current = previous.copy()
            for v, obj in zip(pattern[2:], atom[2:], strict=True):
                if role(obj) != v or current.setdefault(v, obj) != obj:
                    break
            else:
                result = bind(j + 1, current)
                if result is not None:
                    return result
        return None

    match = bind(0, {})
    if match is not None:
        return dict(binding=match, observed=ground(tests[0], match),
                    premises=[ground(a, match) for a in tests[1:]])
    return None


def scope(rows, q):
    return [i for i, r in enumerate(rows[:q["at"]])
            if r["source"] == q["source"] and r["period"] == q["period"]]


def admit(rows, q, indices):
    revoked = set(map(tuple, q["retract"]))
    witnesses = [(j, kind, value) for j in indices for kind, value in sorted(rows[j]["samples"].items())
                 if (j, kind) not in revoked]
    admitted, blocked, evidence, lost = [], {}, {}, []
    for i in indices:
        row = rows[i]
        if not row["usable"] or i in q["withdraw"]:
            continue
        if any((i, kind) in revoked for kind in row["samples"]):
            lost.append(i)
            continue
        reasons = []
        if row["tree"]["body"]:
            for j, kind, sample in witnesses:
                match = counterexample(row["tree"], sample)
                if match is not None:
                    reasons.append([j, kind])
                    evidence.setdefault(str(i), []).append(dict(
                        rule=row["version"], event=j, kind=kind, period=rows[j]["period"],
                        source=rows[j]["source"], version=rows[j]["version"],
                        ticket=rows[j]["tickets"][kind], **match))
        if reasons:
            blocked[str(i)] = reasons
        else:
            admitted.append(i)
    return dict(admitted=admitted, blocked=blocked, evidence=evidence, lost_support=lost)


def all_supports(source, context, goal):
    """Enumerate all source sets in a goal-directed traversal, including ties."""
    empty = {"+": [], "-": []}
    rules = {i: t for i, t in source.items() if t["body"]}
    if goal is None or context is None or not acyclic(rules):
        return empty
    direct = {i: t["head"] for i, t in source.items() if not t["body"]}
    names = {obj for a in [*direct.values(), *context, goal] for obj in a[2:]}

    @lru_cache(None)
    def visit(atom):
        supports = {frozenset([i]) for i, known in direct.items() if tuple(known) == atom}
        if list(atom) in context:
            supports.add(frozenset())
        for i, tree in rules.items():
            head = tree["head"]
            if atom[0] != head[0] or signature(atom) != signature(head):
                continue
            bound = dict(zip(head[2:], atom[2:], strict=True))
            tests = premises(tree)
            free = sorted({v for a in tests for v in a[2:]} - bound.keys())
            for values in product(*([x for x in names if role(x) == v] for v in free)):
                match = {**bound, **dict(zip(free, values, strict=True))}
                ways = []
                for item in tests:
                    need = ground(item, match)
                    choices = visit(tuple(need))
                    if not choices or visit(tuple(opposite(need))):
                        break
                    ways.append(choices)
                else:
                    for combination in product(*ways):
                        supports.add(frozenset([i]).union(*combination))
        return supports

    return {sign: sorted(sorted(xs) for xs in visit((sign, *goal[1:]))) for sign in "+-"}


def review(book, question, structured=False):
    q = interpret(question, structured)
    rows = project(book[:q["at"]], structured)
    indices = scope(rows, q)
    status = admit(rows, q, indices)
    allowed = status["admitted"]
    context, goal = q["context"], q["goal"]
    result = dict(status, context=context, goal=goal, at=q["at"], source=q["source"], period=q["period"],
                  withdraw=q["withdraw"], retract=q["retract"])
    result["supports"] = all_supports({i: rows[i]["tree"] for i in allowed}, context, goal)
    if context is None or goal is None:
        return dict(result, memory=None, static=None, exact=None, stripped=None, scratch=None, empty=None,
                    proof=None, reason="language")

    def knowledge(indexes):
        return {rows[i]["pin"]: rows[i]["tree"] for i in indexes}

    source = knowledge(allowed)
    decision = prove(source, context, goal)
    last = admit(rows, q, indices[-1:])["admitted"]
    exact = stripped = None
    if not structured:
        facts = [i for i in allowed if not rows[i]["tree"]["body"]]
        texts = [book[i]["session"]["source"]["quote"] for i in facts] + question["context"]
        heads = [rows[i]["tree"]["head"] for i in facts] + context
        if opposite(goal) not in heads:
            if question["query"] in texts:
                exact = True
            if question["query"].rstrip("?.") in [s.rstrip("?.") for s in texts]:
                stripped = True
    return dict(result, memory=decision["answer"], proof=decision["proof"], reason=decision["reason"],
                static=static(list(source.values()), context, goal), exact=exact, stripped=stripped,
                scratch=prove(knowledge(last), context, goal)["answer"], empty=prove({}, context, goal)["answer"])


def run(job):
    if "teach" in job:
        return train(job["teach"], job["mode"])
    return [review(job["book"], q) for q in job["questions"]]


if __name__ == "__main__":
    serve(run)
