"""Read local question constituents. No snapshot, catalog or proof input."""
import copy
import re
from obligation import ACTIONS, arithmetic, hints, interval, language, lesson, projection, shape, source


def cite(text, start, end, origin="question"):
    return dict(from_=origin, span=[start, end], quote=text[start:end])


def rule(name):
    return dict(from_="contract", rule=name)


def learned(event, text):
    return dict(from_="lesson", event=event, span=[0,len(text)], quote=text)


def candidate(ob, words, evidence):
    return dict(obligation=ob, wording=words, grounds=evidence)


def legacy(m):
    ob = projection(m)
    cites = {k:dict(from_="question", **v) for k,v in m["citations"].items()}
    item = learned(m["event"], m["explanation"])
    numeric = m["theory"] == "integer"
    area = cites["domain" if numeric else "area"]
    term = cites["owner" if numeric else "term"]
    grounds = dict(theory=[item], domain=[area], domain_event=[area], concept=[term,item],
        definition=[item], transformation=[item], source=[item] if numeric else [cites["source"]],
        role=[cites["direction" if numeric else "action"]], boundary=[rule("reached point")],
        result=[cites["effect" if numeric else "verb"]], conditions=[])
    if m.get("source_event"):
        grounds["source"].append(dict(from_="lesson",event=m["source_event"]))
    if m.get("domain_event"):
        grounds["domain_event"].append(dict(from_="lesson",event=m["domain_event"]))
    if numeric:
        grounds["conditions"] = [cites["lo"], cites["hi"], term,rule("closed endpoints of confirmed quantity")]
        if m["origin_slot"] is None:
            grounds["source"].append(rule("unrestricted unless confirmed definition names an argument"))
    elif "context" in cites:
        grounds["conditions"] = [cites["context"], cites["action"]]
    else:
        grounds["conditions"] = [rule("no further question restriction")]
    if not numeric and language.ACTIONS[cites["action"]["quote"].casefold()]=="join":
        grounds["role"].extend([cites["source"],rule("frozen shorthand ties join side to input side")])
    return candidate(ob, hints(m), grounds)


SIDES = {"первого":0,"второго":1,"слева":0,"справа":1}
USES = {"для проверки префикса":"prefix.receiver", "на проверку префикса":"prefix.receiver",
        "при сравнении с репликами":"membership.needle", "для сравнения с репликами":"membership.needle",
        "для первой позиции склейки":"join.0","для второй позиции склейки":"join.1",
        "на первом месте при склейке":"join.0","на втором месте при склейке":"join.1"}
PROMPTS = {"source":"Из первого или второго текста берётся значение?",
           "role":"Какую позицию при употреблении должен занимать результат?",
           "interval":"Каковы нижняя и верхняя границы интервала включительно?"}
SIDE_ANSWERS = {"первого":0, "из первого текста":0, "второго":1, "из второго текста":1}
ROLE_ANSWERS = dict(USES, первая="join.0", вторая="join.1", первую="join.0", вторую="join.1")


def alternatives(words):
    return "|".join(re.escape(s) for s in sorted(set(words), key=len, reverse=True))


class Fragments:
    """Consume anchored constituents with original spans; even punctuation is explicit."""
    def __init__(self, question, forms, areas):
        self.question = question
        self.pos = 0
        self.values = {}
        self.grounds = {}
        self.extra = []
        self.residue = []
        terms = alternatives(forms)
        # Bind the named object to its local verb/preposition, regardless of clause order.
        # A previously unseen object can also be named without quotation marks.
        # End the object at a constituent boundary; never discard leftover modifiers.
        unknown = (r"(?P<unknown>[а-яё][\w-]*(?:\s+[а-яё][\w-]*)*?)"
                   r"(?=\s+(?:из|для|при|в|на|и|от|до|после|не)\b|[\s,:?.]*$|[,:?.])")
        known = [r"«(?P<quoted>[^«»?]+)»"]
        if terms:
            known.append(rf"(?P<named>{terms})(?![\w-])")
        name = "(?:" + "|".join([*known,unknown]) + ")"
        self.specs = [
            ("area", r"в\s+(?P<value>" + alternatives(areas) + r"|модуле [a-z]+)"),
            ("text", r"(?:получить|получают|вычислить|сформировать|формируется|получается)\s+" + name),
            ("how", r"каким образом|как именно|как"),
            ("integer", r"(?:какое условие (?:проверяют )?для|проверка для|какова проверка для)\s+" + name),
            ("effect", r"(?:и\s+)?(?:что (?:вернёт|вернет) ветвь|каков (?:исход|результат) ветви|результат ветви)"),
            ("antecedents", r"даны (?:первый и второй|второй и первый) тексты"),
            ("anaphor", r"из этого текста|из него"),
            ("source_choice", r"из (?:первого или второго|второго или первого) текста"),
            ("source", r"из (?P<side>первого|второго) текста"),
            ("source", r"(?:вход|источник) (?P<side>слева|справа)"),
            ("role_side", r"(?:место|позиция) (?P<side>слева|справа) при склейке"),
            ("context", r"именно при (?P<value>" + alternatives(language.CONTEXTS) + ")"),
            ("role", alternatives(USES)),
            ("join_gap", r"при склейке"),
            ("bounds", r"(?:интервал |диапазон )?от (?P<lo>\w+) до (?P<hi>\w+)(?: включительно)?"),
            ("restriction", r"(?P<negative>не )из (?P<excluded>первого|второго) текста"),
            ("restriction", r"не для (?P<excluded_role>первой|второй) позиции склейки"),
            ("restriction", r"(?P<order>до|после) (?P<target>склейки|проверки префикса|сравнения с репликами)"),
            ("restriction", r"(?P<boundary>при входе в функцию|за весь вызов)"),
            ("restriction", r"(?P<sign>не включая границы|исключая границы)"),
            ("courtesy", r"пожалуйста"),
        ]

    def read(self):
        q = self.question
        while self.pos < len(q):
            separator = re.match(r"[\s,:?.]+", q[self.pos:])
            if separator:
                self.pos += separator.end()
                continue
            for key, pattern in self.specs:
                m = re.compile("(?:" + pattern + r")(?![\w-])", re.I).match(q, self.pos)
                if m:
                    self.capture(key, m)
                    self.pos = m.end()
                    break
            else:
                token = re.compile(r"\w+|.", re.S).match(q, self.pos)
                self.residue.append(cite(q, *token.span()))
                self.pos = token.end()
        return self

    def capture(self, key, m):
        value = m[0].lower()
        evidence = cite(self.question, *m.span())
        if key == "restriction":
            groups = m.groupdict()
            if groups.get("negative"):
                relation = dict(owner="source",relation="positional",sign="negative",
                                value=SIDES[m["excluded"].lower()])
            elif groups.get("excluded_role"):
                relation = dict(owner="consumer",relation="role",sign="negative",
                                value="join.0" if m["excluded_role"].lower()=="первой" else "join.1")
            elif groups.get("order"):
                relation = dict(owner="transformation",relation=m["order"].lower(),
                                sign="positive", value=m["target"].lower())
            elif groups.get("boundary"):
                relation = dict(owner="result",relation="boundary",sign="positive",value=value)
            else:
                relation = dict(owner="confirmed_quantity",relation="endpoints",sign="negative",value="included")
            self.extra.append((relation,evidence))
            return
        if key == "source":
            value = SIDES[m["side"].lower()]
        elif key == "role_side":
            key, value = "role", "join." + str(SIDES[m["side"].lower()])
        elif key == "role":
            value = USES[value]
        elif key == "context":
            value = m["value"].casefold()
        elif key in ("text","integer"):
            value = (m["quoted"] or m.groupdict().get("named") or m["unknown"]).strip()
        elif key == "area":
            value = m["value"].lower()
        elif key == "bounds":
            try:
                value = [arithmetic.numeral(m[k]) for k in ("lo","hi")]
            except language.Undetermined:
                self.residue.append(evidence)
                return
        self.values.setdefault(key, []).append(value)
        self.grounds.setdefault(key, []).append(evidence)


def clarify(field, reply):
    key = reply.strip().lower().rstrip(".?!")
    if field == "source" and key in SIDE_ANSWERS:
        return source(SIDE_ANSWERS[key])
    if field == "role":
        return ROLE_ANSWERS.get(key)
    if field == "interval":
        m = re.fullmatch(r"(?:от )?(\d{1,3}) до (\d{1,3})(?: включительно)?", key)
        if m and int(m[1]) <= int(m[2]):
            return interval(int(m[1]), int(m[2]))
    return None


def resolve_gap(record, gap, reply, limit=None):
    before = copy.deepcopy(record)
    result = dict(state="missing", candidates=[record], gap=gap, prompt=PROMPTS[gap])
    if reply is None:
        return result
    value = clarify(gap, reply)
    if value is None or (limit is not None and value not in limit):
        return dict(**result, reply_error="outside_requested_slot")
    field = "conditions" if gap == "interval" else gap
    ob = record["obligation"]
    if gap == "interval":
        ob[field] = [value]
    else:
        ob[field] = value
    record["grounds"][field].append(cite(reply,0,len(reply),"clarification"))
    return dict(state="unique", candidates=[record], clarification=dict(
        gap=gap, prompt=PROMPTS[gap], reply=reply, before=before))


def frozen_lookup_failure(question, ledger, reason):
    """Classify a lookup already reached by the frozen reader, in its original scope."""
    if reason == "no_unique_confirmed_sense":
        match = next(m for p in arithmetic.QUESTIONS if (m := p.fullmatch(question)))
        area = match["domain"].casefold()
        domain = arithmetic.DOMAINS.get(area, area.removeprefix("модуле "))
        term = "owner"
        # 0.51 requires explicit domain membership, including for historical names.
        definitions = [(event, entry) for event, entry in
                       language.entries(ledger, "entity", match[term], domain)
                       if domain in entry["scope"]]
    elif reason in {"ambiguous_domain", "no_unique_confirmed_transformation",
                    "outside_text_definition_grammar", "unknown_text_instruction",
                    "conflicting_sign_definition"}:
        match = next(m for p in language.PATTERNS if (m := p.fullmatch(question)))
        area = match["area"].casefold()
        places = language.entries(ledger, "domain", area, "*")
        if len(places) > 1:
            return dict(state="ambiguous", area=cite(question, *match.span("area")),
                        alternatives=[dict(event=i, domain=e["value"]) for i, e in places], candidates=[])
        if places:
            domain = places[0][1]["value"]
        elif area in ("детекторе обращения", "модуле обращения"):
            domain = "hotword"
        else:
            # At this point 0.52 has validated the literal module spelling.
            domain = area.removeprefix("модуле ")
        term = "term"
        definitions = language.entries(ledger, "entity", match[term], domain)
    else:
        return None

    mention = cite(question, *match.span(term))
    if not definitions:
        return dict(state="unknown_concept", term=mention, candidates=[])
    senses = [dict(event=i, definition=e["explanation"]) for i, e in definitions]
    if len(definitions) > 1:
        return dict(state="ambiguous", term=mention, alternatives=senses, candidates=[])
    return dict(state="unsupported", term=mention, domain=domain, lesson=senses[0],
                reason=reason, candidates=[])


def interpret(question, events, reply=None):
    try:
        frozen = language.read(events, question, True)
    except language.Undetermined as exc:
        previous_reason = str(exc)
    else:
        return dict(state="unique", route="frozen_language", candidates=[legacy(frozen)])
    ledger = language.Ledger(events)
    failure = frozen_lookup_failure(question, ledger, previous_reason)
    if failure is not None:
        return failure
    active = ledger.active
    forms = [s for e in active.values() if e["head"]=="entity" for s in e["forms"]]
    areas = [s for e in active.values() if e["head"]=="domain" for s in e["forms"]]
    parts = Fragments(question, forms, [*arithmetic.DOMAINS, *areas]).read()
    vals, refs = parts.values, parts.grounds
    def stopped(state, reason):
        return dict(state=state, reason=reason, fragments=refs, residual=parts.residue,
                    constraints=parts.extra, candidates=[])
    if parts.residue:
        return stopped("unparsed","unbound_question_fragment")
    if "anaphor" in vals or "antecedents" in vals:
        if ("anaphor" not in vals or "antecedents" not in vals or "source_choice" in vals
                or refs["antecedents"][0]["span"][1] > refs["anaphor"][0]["span"][0]):
            return stopped("unparsed","unbound_antecedent")
        vals["source_choice"] = [True]
        refs["source_choice"] = refs["antecedents"] + refs["anaphor"]
    if any(len(v)>1 for k,v in vals.items() if k != "courtesy"):
        return stopped("unparsed","multiple_relations_require_attachment")
    modes = [k for k in ("integer","text") if k in vals]
    if len(modes)!=1 or "area" not in vals:
        return stopped("unparsed","request_or_scope_unbound")
    mode, area = modes[0], vals["area"][0]
    term = vals[mode][0]
    places = language.entries(ledger,"domain",area,"*")
    if len(places)>1:
        return dict(state="ambiguous", alternatives=[dict(event=i,domain=e["value"]) for i,e in places],
                    candidates=[], fragments=refs)
    place = places[0][0] if places else None
    domain = places[0][1]["value"] if places else arithmetic.DOMAINS.get(area,area.removeprefix("модуле "))
    matches = language.entries(ledger,"entity",term,domain)
    if not matches:
        loc = refs[mode][0]
        start = loc["span"][0] + loc["quote"].rindex(term)
        return dict(state="unknown_concept", term=cite(question,start,start+len(term)),
                    candidates=[], fragments=refs)
    if len(matches)>1:
        return dict(state="ambiguous", alternatives=[dict(event=i,definition=e["explanation"])
                    for i,e in matches], candidates=[], fragments=refs)
    event, entry = matches[0]
    try:
        theory, transform, slot = lesson(entry)
    except language.Undetermined as exc:
        return stopped("unsupported",str(exc))
    item = learned(event,entry["explanation"])
    if theory!=mode:
        return stopped("unsupported","request_incompatible_with_lesson_theory")
    words = dict(area=area,term=term)
    conditions = []
    holes = []
    source_refs = [item]
    condition_refs = []
    if mode == "integer":
        if slot is None:
            source_refs.append(rule("unrestricted unless confirmed definition names an argument"))
        if any(k in vals for k in ("role","join_gap","source","source_choice","how","context")) or "effect" not in vals:
            return stopped("unsupported","different_arithmetic_obligation")
        role = "interval"
        if "bounds" in vals:
            conditions.append(interval(*vals["bounds"][0]))
            condition_refs = refs["bounds"] + refs[mode] + [rule("closed endpoints of confirmed quantity")]
        else:
            holes.append("interval")
            conditions.append(dict(owner="confirmed_quantity",relation="closed_interval",
                                   sign="positive",bounds="required"))
    else:
        if "how" not in vals or "bounds" in vals or "effect" in vals or ("role" in vals and "join_gap" in vals):
            return stopped("unsupported","additional_or_conflicting_requirement")
        role = vals.get("role",[None])[0]
        if "context" in vals:
            context = vals["context"][0]
            conditions.append(dict(owner="consumer",relation="context",sign="positive",
                                   value=language.CONTEXTS[context]))
            condition_refs = refs["context"]
            words["context"] = context
        if role is None:
            holes.append("role")
            role = dict(binding="required", allowed=["join.0","join.1"] if "join_gap" in vals else sorted(ACTIONS))
        slot = vals.get("source",[None])[0]
        if slot is None and "source_choice" not in vals:
            holes.append("source")
        if "source_choice" in vals and "source" in vals:
            return stopped("unparsed","conflicting_source_relations")
        source_refs = refs.get("source",refs.get("source_choice",[rule("source required")]))
    conditions.extend(c for c,_ in parts.extra)
    condition_refs.extend(e for _,e in parts.extra)
    ob = shape(mode,domain,event,entry["explanation"],transform,source(slot),role,conditions,place)
    if mode=="text" and slot is None:
        ob["source"] = dict(binding="required",slot=None,event=None)
    domain_basis = [dict(from_="lesson",event=place)] if place else [rule("scope designation")]
    grounds = dict(theory=[item],domain=refs["area"]+domain_basis,domain_event=domain_basis,
        concept=refs[mode]+[item],definition=[item],transformation=[item],source=source_refs,
        role=refs.get("role",refs.get("join_gap",refs[mode])),result=refs.get("effect",refs[mode]),
        boundary=[rule("claim at reached use")],conditions=condition_refs or [rule("no stated condition")])
    if mode=="text":
        grounds["result"] = refs["how"] + refs[mode]
    record = candidate(ob,words,grounds)
    for constraint, evidence in parts.extra:
        if constraint["relation"]=="boundary":
            ob["boundary"] = constraint["value"]
            grounds["boundary"] = [evidence]
    if parts.extra:
        return dict(state="unsupported",reason="additional_constraint",candidates=[record])
    if "context" in vals and isinstance(role,str) and conditions[0]["value"] != role.partition(".")[0]:
        return dict(state="unsupported",reason="conflicting_use_context",candidates=[record])
    if "source_choice" in vals:
        variants = []
        for i in (0,1):
            alt = copy.deepcopy(record)
            alt["obligation"]["source"] = source(i)
            variants.append(alt)
        return dict(state="ambiguous",candidates=variants, fragments=refs)
    if holes:
        gap = holes[0]
        limit = None
        if gap=="role":
            limit = role["allowed"]
            if "context" in vals:
                context_kind = conditions[0]["value"]
                limit = [use for use in limit if use.partition(".")[0]==context_kind]
        outcome = resolve_gap(record,gap,reply,limit)
        if len(holes)>1:
            if outcome["state"]=="unique":
                outcome.update(state="missing",gap=holes[1],prompt=PROMPTS[holes[1]],gaps=holes[1:])
            else:
                outcome["gaps"] = holes
        return outcome
    return dict(state="unique",candidates=[record],fragments=refs)
