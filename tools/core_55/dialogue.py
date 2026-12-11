"""Language-only dialogue decisions over frozen 0.54. Imported after trusted reader bootstrap."""
import itertools
import re

from acquisition import (GRAMMAR, PROTECTED, Invalid, atoms, demonstration, digest, explanation, infer,
                         fields, pattern, proposal, render, replay, require)
from constructions import decide, matches
from reader import interpret
from wire import subject_events, text, journal_shape

POLICIES = ("target", "fixed", "first", "schedule")
LIMIT = 6


def read(question, events, journal, mode="C", reply=None):
    text(question, 4096)
    subject_events(events)
    require(mode in ("B", "C", "C0"), "unknown_reader")
    if reply is not None:
        text(reply, 128)
    journal_shape(journal)
    row = decide(question, events, reply, journal, mode)
    return dict(row, question=question, reply=reply)


def groups(question, reading):
    coverage = reading.get("acquisition", {}).get("coverage", {})
    residue = coverage.get("unbound", reading.get("residual", []))
    result = []
    for item in residue:
        lo, hi = item["span"]
        require(question[lo:hi] == item["quote"], "unmapped_residue")
        if result and question[result[-1][1]:lo].isspace():
            result[-1][1] = hi
        else:
            result.append([lo, hi])
    return result


def compatible_fields(question, span, events, journal):
    """Probe only local language substitutions. Never use these hypothetical readings as answers."""
    lo, hi = span
    seq = atoms(question[lo:hi], events)
    if not any(a.kind == "literal" and str(a.value).isalpha() for a in seq):
        return []
    if any(a.value in PROTECTED for a in seq):
        return []
    def substitute(clause):
        return decide(question[:lo]+clause+question[hi:], events, None, journal, "C")
    if substitute("")["state"] == "unique":
        return []
    typed = [a for a in seq if a.kind != "literal"]
    supported = set()
    for name, (field, grammar) in GRAMMAR.items():
        kinds = re.findall(r"{(\w+)}", grammar)
        if sorted(kinds) != sorted(a.kind for a in typed):
            continue
        for binding in itertools.permutations(typed):
            if [a.kind for a in binding] != kinds:
                continue
            values = [a.value for a in binding]
            if name == "interval" and values[0] > values[1]:
                continue
            clause = render(name, values)
            row = substitute(clause)
            if row["state"] == "unique":
                grounds = row["candidates"][0]["grounds"][field]
                if any(g.get("from_") == "question" and
                       max(lo, g["span"][0]) < min(lo+len(clause), g["span"][1]) for g in grounds):
                    supported.add(field)
    return sorted(supported)


def ask(state, kind, prompt, **details):
    if state["cost"] == LIMIT:
        return stop(state, "budget_exhausted")
    state["cost"] += 1
    request = dict(kind=kind, prompt=prompt, **details)
    request["ticket"] = digest([state["episode"], state["cost"], state["history"], request])
    state["request"] = request
    return state


def stop(state, reason):
    state.update(status=reason, request=None)
    return state


def start(question, events, policy, journal, episode, correction=None):
    require(policy in POLICIES, "unknown_policy")
    reading = read(question, events, journal)
    state = dict(episode=episode, policy=policy, question=question, events=events, first=reading,
                 cost=0, status="pending", request=None, history=[], positive=[], negative=[],
                 scope="*", replaces=correction, revision=0)
    if correction is not None:
        old = replay(journal)[correction]
        demo = old["examples"][0]
        require(question == demo["question"] and events == demo["events"], "invalid_correction_context")
        span = demo["span"]
        state["scope"] = old["scope"]
    elif reading["state"] == "missing" and len(reading.get("gaps", [])) <= 1:
        return ask(state, "clarify", reading["prompt"], gap=reading["gap"])
    elif reading["state"] != "unparsed":
        return stop(state, reading["state"])
    else:
        spans = groups(question, reading)
        if policy in ("target", "schedule"):
            options = [(s, compatible_fields(question, s, events, journal)) for s in spans]
            state["localization"] = [dict(span=s, fields=f) for s, f in options]
            spans = [s for s, f in options if f]
            if len(spans) != 1:
                return stop(state, "no_unique_teachable_span")
        if not spans:
            return stop(state, "no_teachable_span")
        span = spans[0]
    state["span"] = span
    quote = question[slice(*span)]
    return ask(state, "explain", f"Что в этом вопросе означает оборот «{quote}»?", quote=quote, span=span)


def validated_demo(demo, question, positive):
    fields(demo, "question", "span", "events", "explanation")
    text(demo["question"], 512)
    text(demo["explanation"], 128)
    sentence = demo["question"].strip()
    require("?" not in sentence.removesuffix("?") and "\n" not in sentence, "one_example_required")
    require(sentence.casefold() != question.strip().casefold(), "original_question_as_example")
    subject_events(demo["events"])
    require(len(demo["events"]) <= 12, "example_context_too_large")
    for event in demo["events"]:
        if event["step"] == "explain":
            require(all(len(event["entry"][k]) <= 4 for k in ("scope","forms")), "example_context_too_large")
    _, _, name, _ = demonstration(demo)
    if positive:
        lo, hi = demo["span"]
        clause = demo["explanation"]
        row = interpret(demo["question"][:lo]+clause+demo["question"][hi:], demo["events"])
        require(row["state"] == "unique", "incomplete_demonstration")
        grounds = row["candidates"][0]["grounds"][GRAMMAR[name][0]]
        require(any(g.get("from_") == "question" and
                    max(lo,g["span"][0]) < min(lo+len(clause),g["span"][1]) for g in grounds),
                "unbound_demonstration")
    # Every received positive is checked, even if induction later selects a different pair.


def regression_on_witness(rule, demo, positive):
    seq = atoms(demo["question"], demo["events"])
    hits = [h for h in matches(rule, seq) if h["span"] == demo["span"]]
    if len(hits) != 1:
        return False
    expected = explanation(demo["explanation"], demo["events"])
    return ((hits[0]["name"], hits[0]["values"]) == expected) == positive


def current_offer(state, journal):
    positive, negative = state["positive"], state["negative"]
    original = {k:state[k] for k in ("question", "span", "events", "explanation")}
    ident = "lesson-"+digest([state["episode"],state["revision"],original,positive,negative,
                              state["scope"],state["replaces"]])
    found = {}
    insufficient = False
    for pair in itertools.combinations(positive, 2):
        for counter in negative:
            event = dict(step="propose", id=ident, scope=state["scope"], examples=list(pair),
                         counterexample=counter)
            try:
                view = proposal(event)
            except Invalid:
                continue
            rule = view["rule"]
            if rule is None:
                insufficient = True
                continue
            if (all(regression_on_witness(rule, d, True) for d in [original,*positive]) and
                    all(regression_on_witness(rule, d, False) for d in negative)):
                found.setdefault(digest(rule), (event,view))
    if len(found) != 1:
        return None, "more_variation" if insufficient and not found else "inconsistent_evidence"
    event, view = next(iter(found.values()))
    fingerprint = view["fingerprint"]
    confirm = dict(step="confirm", id=ident, fingerprint=fingerprint, replaces=state["replaces"])
    prospective = journal+[event,confirm]
    replay(prospective)  # Check the transition without activating knowledge.
    checked = decide(state["question"],state["events"],None,prospective,"C")
    if checked["state"] in ("ambiguous","unsupported") or checked.get("reason")=="unverified_owner":
        return None, "original_constraint_conflict"
    applied = checked.get("acquisition",{}).get("matches",[])
    if not any(h["id"]==ident and h["span"]==state["span"] for h in applied):
        return None, "unbound_original_gloss"
    token = digest([state["episode"],state["revision"],digest(journal),original,positive,negative,
                    event,confirm])
    return dict(event=event, confirm=confirm, rule=view["rule"], token=token), None


def indistinguishable_positions(shows):
    """Report exchangeable input columns only for a genuinely ambiguous frozen induction."""
    try:
        infer(shows)
    except Invalid as exc:
        if str(exc) != "underdetermined_binding":
            return []
    else:
        return []
    columns = {}
    for seq, part, _, _ in map(demonstration, shows):
        for offset, index in enumerate(part):
            atom = seq[index]
            if atom.kind != "literal":
                columns.setdefault((atom.kind, offset), []).append(atom.value)
    return [[left, right] for (kind, left), (other, right) in itertools.combinations(columns, 2)
            if kind == other and columns[kind, left] == columns[other, right]]


def evidence_request(state, kind, variation=False):
    first = state["positive"][:1]
    details = {}
    if kind == "negative":
        prompt = "Дайте близкое неверное толкование той же конструкции в одном учебном примере."
    elif not first:
        prompt = "Покажите один отдельный учебный вопрос с этим оборотом и объясните выделение."
    else:
        prompt = "Дайте другой контекст и измените значения заполнителей."
        if state["policy"] in ("target","first"):
            demo = first[0]
            seq, part, _, _ = demonstration(demo)
            observed = [demonstration(d) for d in state["positive"]]
            details["vary"] = []
            for offset, i in enumerate(part):
                if seq[i].kind == "literal":
                    continue
                values = {row[0][row[1][offset]].value for row in observed
                          if len(row[1]) == len(part)}
                if len(values) == 1:
                    details["vary"].append(dict(position=offset,kind=seq[i].kind,previous=seq[i].value))
            if details["vary"]:
                prompt = "Покажите другое употребление, изменив указанные значения по отдельности."
            else:
                prompt = "Покажите тот же оборот в другом контексте с иным предметом."
        if variation:
            prompt += " Имеющиеся показы оставляют привязку неопределённой."
    if state["policy"] in ("target", "first") and len(state["positive"]) >= 2:
        pairs = indistinguishable_positions(state["positive"])
        if pairs:
            details["distinct_positions"] = pairs
            positions = ", ".join(f"{a+1} и {b+1}" for a, b in pairs)
            witness = ("Дайте отвергнутое толкование, различающее порядок заполнителей."
                       if kind == "negative" else "Дайте положительный показ с локальным объяснением.")
            prompt = f"{witness} Внутри одного оборота задайте разные значения на позициях {positions}."
    return ask(state, kind, prompt, **details)


def advance(state, journal):
    if len(state["positive"]) < 2:
        return evidence_request(state, "positive")
    if not state["negative"]:
        if state["policy"] in ("target","first") and len(state["positive"]) == 2:
            columns = []
            for demo in state["positive"]:
                seq, part, _, _ = demonstration(demo)
                columns.append([seq[i] for i in part])
            if pattern(columns[0]) != pattern(columns[1]):
                return stop(state, "inconsistent_surface")
            if any(a.kind != "literal" and a.value == b.value for a,b in zip(*columns)):
                return evidence_request(state, "positive", variation=True)
        return evidence_request(state, "negative")
    offer, reason = current_offer(state, journal)
    if reason == "more_variation":
        return evidence_request(state, "positive", variation=True)
    if reason:
        return stop(state, reason)
    state["offer"] = offer
    rule = offer["rule"]
    surface = " ".join(str(value) if kind=="literal" else f"[{kind}:{i+1}]"
                       for i,(kind,value) in enumerate(rule["pattern"]))
    clause = GRAMMAR[rule["name"]][1]
    positions = iter(rule["bindings"])
    meaning = re.sub(r"{(\w+)}",lambda m: f"[{m[1]}:{next(positions)+1}]",clause)
    excluded = offer["event"]["counterexample"]["explanation"]
    previous = state["replaces"] or "нет"
    prompt = (f"Оборот «{surface}» означает «{meaning}». Область «{state['scope']}». "
              f"Отвергнуто «{excluded}». Заменяемая версия: {previous}. Подтвердить?")
    return ask(state, "confirm", prompt, proposal=offer)


def reply(state, journal, answer):
    request = state["request"]
    require(request is not None and state["status"] == "pending", "no_pending_request")
    require(answer["ticket"] == request["ticket"], "stale_request")
    kind = request["kind"]
    action = answer["action"]
    state["history"].append(dict(request=request, answer=answer))
    state["request"] = None
    if action == "decline":
        fields(answer, "ticket", "action")
        return stop(state,"teacher_declined"), journal
    if kind == "clarify":
        fields(answer, "ticket","action","value")
        require(action == "clarify", "unexpected_answer")
        text(answer["value"],128)
        state["after"] = read(state["question"],state["events"],journal,reply=answer["value"])
        return stop(state,"clarified"), journal
    if kind == "confirm" and action == "confirm":
        fields(answer, "ticket","action","token","fingerprint")
        offer, _ = current_offer(state,journal)
        require(offer and digest(offer) == digest(state["offer"]) and answer["token"] == offer["token"] and
                answer["fingerprint"] == offer["confirm"]["fingerprint"], "stale_confirmation")
        journal = journal+[offer["event"],offer["confirm"]]
        state["after"] = read(state["question"],state["events"],journal)
        return stop(state,"confirmed"), journal
    state.pop("offer", None)
    state["revision"] += 1
    if kind == "explain" and action == kind:
        fields(answer,"ticket","action","explanation","scope")
        text(answer["explanation"],128)
        explanation(answer["explanation"],state["events"])
        state["explanation"] = answer["explanation"]
        state["scope"] = answer["scope"]
    elif kind == "confirm" and action == "amend":
        fields(answer,"ticket","action","scope","replaces")
        state.update(scope=answer["scope"], replaces=answer["replaces"])
    elif action in ("positive","negative") and kind in (action,"confirm"):
        fields(answer,"ticket","action","demo")
        validated_demo(answer["demo"],state["question"],action=="positive")
        state[action].append(answer["demo"])
    else:
        raise Invalid("unexpected_answer")
    require(isinstance(state["scope"],str) and re.fullmatch(r"\*|[a-z]+",state["scope"]), "invalid_scope")
    return advance(state,journal), journal
