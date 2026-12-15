"""Paired open CL4 lessons for I14. No question plans or hidden test inputs."""
from itertools import combinations


# Feature index is positional within a domain. Surface spelling and the signed
# atom vocabulary are specified separately, without reading the parser tables.
DOMAINS = {
    "archive": ("витрина", "эталон", (
        ("отперта", "отперта"), ("доступна", "доступна"), ("проверена", "проверена"),
        ("освещена", "освещена"), ("сухая", "сухая"))),
    "nursery": ("теплица", "инкубатор", (
        ("освещена", "освещена"), ("тёплая", "теплая"), ("проверена", "проверена"),
        ("доступна", "доступна"), ("отперта", "отперта"))),
}


def _case(domain, pair, kind):
    noun, label, lexicon = DOMAINS[domain]
    i, j = pair
    a, b = lexicon[i][0], lexicon[j][0]
    p, q = lexicon[i][1], lexicon[j][1]
    var = "?" + noun

    def rule(first):
        return dict(body=[["+", first, var], ["+", q, var]],
                    head=["+", label, var], unless=None)

    target = rule(p)
    options = [target]
    clear = f"Если {noun} {a} и она {b}, то она — «{label}»."
    sentence = clear
    clarify = reply = None
    if domain == "nursery" and kind in ("direct", "reverse"):
        sentence = f"Когда {noun} {a} и она {b}, {noun} называется «{label}»."
    elif kind in ("clarified", "ambiguous"):
        sentence = f"Если {noun} открыта и она {b}, то она — «{label}»."
        options = [target, rule("доступна")]
        if kind == "clarified":
            clarify, reply = clear, [target]
    elif kind == "ellipsis":
        # A recoverable shared subject in Russian, outside CL4 clause syntax.
        sentence = f"Если {noun} {a} и {b}, то она — «{label}»."

    def sample(name, sign, mode):
        subject = f"{noun.title()} {name}"
        obj = noun + ":" + name.lower()
        focus = "-" if mode == "opposite" else "+"
        texts = [f"{subject} {'не ' if focus == '-' else ''}{a}."]
        atoms = [[focus, p, obj]]
        if mode != "missing":
            texts.append(f"{subject} {b}.")
            atoms.append(["+", q, obj])
        predicate = "не " if sign == "-" else ""
        query = f"{subject} {predicate}считается «{label}»"
        return texts, atoms, query, [sign, label, obj]

    text = dict(text=sentence, clarify=clarify, consent=True)
    structured = dict(text=options, clarify=reply, consent=True)
    for role, name, sign, mode in (
            ("positive", "Зола", "+", "full"),
            ("negative", "Ртуть", "-", "missing" if kind == "incomplete" else "opposite")):
        texts, atoms, claim, head = sample(name, sign, mode)
        text[role] = texts + [claim + "."]
        structured[role] = atoms + [head]

    supported = kind not in ("ambiguous", "incomplete")
    probes = []
    for name, sign, mode in (("Ирис", "+", "full"), ("Кварц", "-", "full"),
                             ("Флокс", "+", "missing"), ("Лазурь", "+", "opposite")):
        texts, atoms, claim, head = sample(name, sign, mode)
        probes.append(dict(context=texts, query=claim + "?", atoms=atoms, goal=head,
                           expected=(sign == "+") if supported and mode == "full" else None))
    return dict(domain=domain, kind=kind, gold=(1 << i) | (1 << j), rule=target,
                supported=supported, text=text, structured=structured, probes=probes)


def material():
    cases = []
    for domain, (_, _, lexicon) in DOMAINS.items():
        for i, j in combinations(range(5), 2):
            cases.append(_case(domain, (i, j), "direct"))
            cases.append(_case(domain, (j, i), "reverse"))
        index = {atom: i for i, (_, atom) in enumerate(lexicon)}
        for kind in ("clarified", "ambiguous", "ellipsis", "incomplete"):
            cases.append(_case(domain, (index["отперта"], index["проверена"]), kind))
    return cases


def _anchor(domain, tree):
    """Translate only the acquired rule; no comparison against its answer key."""
    noun, label, lexicon = DOMAINS[domain]
    var = "?" + noun
    if tree["head"] != ["+", label, var] or tree["unless"] or len(tree["body"]) != 2:
        return None
    bits = {("+", atom, var): 1 << i for i, (_, atom) in enumerate(lexicon)}
    left, right = (bits.get(tuple(a)) for a in tree["body"])
    return left | right if left and right and left != right else None


def _check_proof(case, probe, pin, result):
    """Independent expected derivation for this one-rule, two-premise fixture."""
    if result["answer"] is None:
        return None
    if probe["expected"] is None or result["answer"] != probe["expected"]:
        return False
    obj = probe["goal"][2]
    target = case["rule"]
    var = target["head"][2]
    children = []
    for i, (sign, predicate, role) in enumerate(target["body"]):
        if var != role or probe["atoms"][i] != [sign, predicate, obj]:
            return False
        children.append(dict(atom=probe["atoms"][i], source=f"context:{i}", children=[]))
    expected = dict(atom=target["head"][:2] + [obj], binding={var: obj},
                    source=pin, children=children)
    return result["proof"] == expected


def _track(case, event, path, bridge):
    from cl4_dialogue import active, digest, simulate
    from cl4_reason import interpret, prove

    structured = path == "structured"
    session = simulate(event, case[path], structured)
    pin = digest(session)
    knowledge, _ = active([dict(session=session, pin=pin)])
    anchor = _anchor(case["domain"], knowledge[pin]) if pin in knowledge else None
    followup = bridge(anchor, case["gold"])
    expected = case["structured"]
    options = session["options"]
    language_ok = (sorted(map(digest, options)) == sorted(map(digest, expected["text"]))
                   and (case["kind"] == "ambiguous" or session["tree"] == case["rule"])
                   and all(session[key] == expected[role]
                           for key, role in (("yes", "positive"), ("no", "negative"))
                           if key in session))
    status = {"ambiguous": "ambiguous", "incomplete": "incomplete"}.get(case["kind"], "supported")
    exact = (session["usable"] == case["supported"] and session["status"] == status
             and session["tree"] == (None if status == "ambiguous" else case["rule"]))
    responses = []
    for probe in case["probes"]:
        if structured:
            context, goal = probe["atoms"], probe["goal"]
        else:
            context, goal = interpret(dict(context=probe["context"], query=probe["query"]))
        valid = context == probe["atoms"] and goal == probe["goal"]
        if context is None or goal is None:
            result = dict(answer=None, reason="language", proof=None)
        else:
            result = prove(knowledge, context, goal)
        proof_ok = _check_proof(case, probe, pin, result)
        if proof_ok and (not valid or knowledge.get(pin) != case["rule"]):
            proof_ok = False
        responses.append(dict(context=context, goal=goal, input_exact=valid, **result,
                              expected=probe["expected"], proof_ok=proof_ok))
    return dict(session=session, pin=pin, anchor=anchor, followup=followup,
                language_exact=language_ok, acquisition_exact=exact, responses=responses)


def _totals(rows, path):
    tracks = [r[path] for r in rows]
    responses = [a for t in tracks for a in t["responses"]]
    return dict(
        lessons=len(rows), supported=sum(r["case"]["supported"] for r in rows),
        language_exact=sum(t["language_exact"] for t in tracks),
        acquisition_exact=sum(t["acquisition_exact"] for t in tracks),
        questions=sum(t["session"]["cost"] for t in tracks),
        admitted=sum(t["session"]["usable"] for t in tracks),
        wrong_admit=sum(r[path]["session"]["usable"] and not r[path]["acquisition_exact"] for r in rows),
        missed_admit=sum(r["case"]["supported"] and not r[path]["session"]["usable"] for r in rows),
        correct_anchors=sum(r["case"]["supported"] and r[path]["anchor"] == r["case"]["gold"]
                            for r in rows),
        refused_anchors=sum(t["anchor"] is None for t in tracks),
        probes=len(responses), input_exact=sum(a["input_exact"] for a in responses),
        answerable=sum(a["expected"] is not None for a in responses),
        correct=sum(a["answer"] is not None and a["answer"] == a["expected"] for a in responses),
        wrong_sign=sum(a["answer"] is not None and a["expected"] is not None
                       and a["answer"] != a["expected"] for a in responses),
        false_answer=sum(a["answer"] is not None and a["expected"] is None for a in responses),
        missed=sum(a["answer"] is None and a["expected"] is not None for a in responses),
        correct_abstain=sum(a["answer"] is None and a["expected"] is None for a in responses),
        proven=sum(a["proof_ok"] is True for a in responses),
        invalid_proofs=sum(a["proof_ok"] is False for a in responses))


def run(bridge):
    rows = []
    paths = ("text", "structured")
    for i, case in enumerate(material()):
        event = ["i14", case["domain"], i]
        rows.append(dict(case=case, **{p: _track(case, event, p, bridge) for p in paths}))
    summary = {}
    for name, group in (("main", [r for r in rows if r["case"]["kind"] in ("direct", "reverse")]),
                        ("controls", [r for r in rows if r["case"]["kind"] not in ("direct", "reverse")]),
                        ("all", rows)):
        summary[name] = {p: _totals(group, p) for p in paths}
    return dict(rows=rows, summary=summary)
