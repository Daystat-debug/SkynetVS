"""An in-memory teacher protocol. Only the simulator can see future replies."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cognitive_core import ask, digest, learned, stop
from cl4_language import PROPS, readings, serve


def opposite(atom):
    return ["-" if atom[0] == "+" else "+", *atom[1:]]


def premises(tree):
    return tree["body"] + ([opposite(tree["unless"])] if tree["unless"] else [])


def ground(atom, binding):
    return atom[:2] + [binding[v] for v in atom[2:]]


def parse(value, structured):
    if structured:
        return value
    choices = [c["obligation"] for c in readings(value)]
    reserved = {w for forms in PROPS.values() for w in forms}
    for t in choices:
        for a in [t["head"], *premises(t)]:
            if "ё" in a[1] and a[1].replace("ё", "е") in reserved:
                return []
    return choices


def facts(values, structured=False):
    if structured:
        return values
    result = []
    for value in values:
        choices = parse(value, False)
        if len(choices) != 1 or choices[0]["body"]:
            return None
        result.append(choices[0]["head"])
    return result


def observe(tree, sample, positive):
    """Match one world with one individual per role. Unknown is never false."""
    if not sample or any(opposite(x) in sample for x in sample):
        return None
    binding = {}
    for atom in sample:
        for obj in atom[2:]:
            role = "?" + obj.split(":")[0]
            if binding.setdefault(role, obj) != obj:
                return None
    required = premises(tree)
    variables = {v for a in [*required, tree["head"]] for v in a[2:]}
    if not variables <= binding.keys():
        return None
    outcome = ground(tree["head"], binding)
    if (outcome if positive else opposite(outcome)) not in sample:
        return None
    tests = [ground(a, binding) for a in required]
    return dict(binding=binding, tests=[1 if a in sample else -1 if opposite(a) in sample else 0
                                       for a in tests])


def assess(tree, yes, no):
    if not tree["body"]:
        return "supported" if yes == [tree["head"]] else "unverified"
    p = observe(tree, yes, True)
    n = observe(tree, no, False)
    if not p or not n or p["binding"] == n["binding"]:
        return "incomplete"
    if set(p["tests"]) != {1} or 0 in n["tests"]:
        return "incomplete"
    if all(t == 1 for t in n["tests"]):
        return "counterexample"
    return "supported"


def receive(state, message):
    q = state.get("request")
    if not q or message["ticket"] != q["ticket"] or message["proposal"] != q["proposal"]:
        raise ValueError("stale reply")
    state["history"].append(dict(question=q, reply=message))
    state["request"] = None
    return message["value"]


def question(state, kind, prompt, proposal):
    request = ask(state, kind, prompt, proposal=digest(proposal), choices=proposal)["request"]
    if request is None:
        raise ValueError("question budget")
    return request


def respond(q, value):
    return dict(ticket=q["ticket"], proposal=q["proposal"], value=value)


def learn(event, text, teacher, structured=False):
    options = parse(text, structured)
    state = dict(episode=digest([event, text]), cost=0, history=[], event=event,
                 source=text if structured else learned(event, text), options=options,
                 tree=None, saved=False, usable=False)

    def query(key, prompt, proposal):
        q = question(state, key, prompt, proposal)
        return receive(state, teacher(q))

    if not options:
        return stop(state, "unsupported")
    if len(options) > 1:
        reply = query("clarify", "Уточните смысл, повторив фразу без неоднозначности.", options)
        picked = parse(reply, structured) if reply else []
        if len(picked) != 1 or picked[0] not in options:
            return stop(state, "ambiguous")
        options = picked
    tree = state["tree"] = options[0]
    if query("consent", "Сохранить это чтение для проверки?", tree) is not True:
        return stop(state, "declined")
    state["saved"] = True
    is_rule = bool(tree["body"])
    yes = query("positive", "Приведите пример с условиями и выводом." if is_rule else
                "Каким вторым наблюдением подтверждается факт?", tree)
    no = query("negative", "Приведите контрастный случай с противоположным исходом.", tree) if is_rule else []
    state["yes"], state["no"] = facts(yes, structured), facts(no, structured)
    status = assess(tree, state["yes"], state["no"])
    state["usable"] = status == "supported"
    return stop(state, status)


def simulate(event, lesson, structured=False):
    return learn(event, lesson["text"], lambda q: respond(q, lesson[q["kind"]]), structured)


def record(event, lesson):
    session = simulate(event, lesson)
    return dict(session=session, pin=digest(session))


def active(book, revoked=()):
    """Preserve conflicting assertions but discharge neither of them."""
    if len({r["pin"] for r in book}) != len(book) or not set(revoked) <= {r["pin"] for r in book}:
        raise ValueError("version")
    pool = {}
    for row in book:
        s = row["session"]
        if digest(s) != row["pin"]:
            raise ValueError("changed session")
        if s["usable"] and row["pin"] not in revoked:
            pool[row["pin"]] = s["tree"]
    # Preserve both sides as blockers for later entailment checks.
    conflicts = {key for key, t in pool.items() if dict(t, head=opposite(t["head"])) in pool.values()}
    return {k: v for k, v in pool.items() if k not in conflicts}, sorted(conflicts)


if __name__ == "__main__":
    serve(lambda x: simulate(x["event"], x["lesson"], x["structured"]))
