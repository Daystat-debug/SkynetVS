"""Apply confirmed constructions to the question; no access to the proof catalog."""
from acquisition import (GRAMMAR, TOKEN, Invalid, atoms, digest, infer, language, pattern,
                         render, replay, require)
from reader import Fragments, USES, arithmetic, interpret
from obligation import RESULT, interval, source


def matches(rule, seq, whole=False):
    width = len(rule["pattern"])
    if whole and len(seq) != width:
        return
    for i in range(len(seq) - width + 1):
        window = seq[i:i+width]
        if pattern(window) != rule["pattern"]:
            continue
        j = i + rule["offset"]
        values = [seq[j+b].value for b in rule["bindings"]]
        slots = [dict(kind=seq[j+b].kind, value=seq[j+b].value, span=[seq[j+b].start, seq[j+b].end])
                 for b in rule["bindings"]]
        yield dict(span=[seq[j].start, seq[j+rule["width"]-1].end], slots=slots,
                   name=rule["name"], values=values, clause=render(rule["name"], values))


def hits(question, events, active, mode):
    seq = atoms(question, events)
    areas = {a.value.split()[1] for a in seq if a.kind == "area"}
    scoped = [r for r in active.values() if r["scope"] == "*" or areas == {r["scope"]}]
    found = []
    for record in scoped:
        if mode == "C":
            groups = [(record["rule"], None)] if record["rule"] else []
        else:
            groups = []
            for demo in record["examples"]:
                try:
                    groups.append((infer([demo], whole=True, counter=record["counterexample"]), demo["question"]))
                except Invalid:
                    continue
        for rule, example in groups:
            for hit in matches(rule, seq, mode == "B"):
                hit.update(id=record["id"], fingerprint=record["fingerprint"])
                if example is not None:
                    left, right = (set(TOKEN.findall(s.casefold())) for s in (example, question))
                    hit.update(example=example, similarity=len(left & right)/len(left | right))
                found.append(hit)
    if mode == "B" and found:
        best = max(item["similarity"] for item in found)
        return [item for item in found if item["similarity"] == best]
    return found


def edits_for(hits):
    edits = []
    for h in sorted(hits, key=lambda x: (x["span"], x["id"])):
        if edits and h["span"][0] < edits[-1]["span"][1]:
            if (h["span"], h["name"], h["values"]) == (
                    edits[-1]["span"], edits[-1]["name"], edits[-1]["values"]):
                continue
            raise Invalid("overlapping_bindings")
        edits.append(h.copy())
    return edits


def splice(question, edits):
    """Record a reversible map from normalized clause spans to original text ranges."""
    pieces, mapping = [], []
    cursor = 0
    pos = 0
    for edit in edits:
        lo, hi = edit["span"]
        prefix = question[cursor:lo]
        pieces.extend([prefix, edit["clause"]])
        mapping.append((pos, pos+len(prefix), cursor, lo, False))
        pos += len(prefix)
        end = pos+len(edit["clause"])
        mapping.append((pos, end, lo, hi, True))
        edit["normalized_span"] = [pos, end]
        pos, cursor = end, hi
    pieces.append(question[cursor:])
    mapping.append((pos, pos+len(question)-cursor, cursor, len(question), False))
    return "".join(pieces), mapping


def original_coordinates(obj, question, mapping):
    if isinstance(obj, list):
        return [original_coordinates(x, question, mapping) for x in obj]
    if not isinstance(obj, dict):
        return obj
    if obj.get("from_") == "question" and "span" in obj:
        lo, hi = obj["span"]
        intervals = [(a if replaced else a+max(lo-start, 0),
                      b if replaced else a+min(hi, end)-start)
                     for start, end, a, b, replaced in mapping if max(start, lo) < min(end, hi)]
        require(intervals, "unmapped_ground")
        left, right = intervals[0][0], intervals[-1][1]
        return dict(obj, span=[left, right], quote=question[left:right])
    return {k:original_coordinates(v, question, mapping) for k,v in obj.items()}


def edit_facts(edit):
    """The local contribution, independent of other edits or a proof candidate."""
    name, values = edit["name"], edit["values"]
    if name in ("join","prefix","membership"):
        return dict(role=USES[edit["clause"]])
    if name == "interval":
        return fragment_facts("bounds", values)
    if name in ("value","quantity"):
        return fragment_facts("text" if name == "value" else "integer", values[0])
    if name == "branch":
        return {"result":"branch_consequence"}
    if name == "scope":
        return {"area":values[0]}
    require(name == "source", "unknown_primitive")
    return fragment_facts("source", values[0])


def candidate_facts(candidate):
    words = candidate["wording"]
    return dict(candidate["obligation"], term=words["term"].casefold(), area=words["area"].casefold())


def ownership(edit, candidate):
    field = GRAMMAR[edit["name"]][0]
    refs = candidate["grounds"][field]
    linked = any(g.get("from_") == "question" and overlaps(edit["normalized_span"], g["span"]) for g in refs)
    correct = not differences(edit_facts(edit), candidate_facts(candidate))
    if edit["name"] == "interval":
        low, high = edit["values"]
        correct = correct and low <= high
    return dict(field=field, grounded=linked, correct=correct, lesson=edit["id"], span=edit["span"])


def frozen_read(question, events, reply):
    result = interpret(question, events, reply)
    if reply is not None and not ("clarification" in result or "reply_error" in result):
        return dict(state="unparsed", reason="unsolicited_clarification", candidates=[])
    return result


def implicit_join(candidate):
    return any(g.get("rule") == "frozen shorthand ties join side to input side"
               for g in candidate["grounds"]["role"])


def fragments(question, events):
    entries = language.Ledger(events).active.values()
    def forms(head):
        return [s for entry in entries if entry["head"] == head for s in entry["forms"]]
    return Fragments(question, forms("entity"), [*arithmetic.DOMAINS, *forms("domain")]).read()


def condition_refines(original, actual):
    if original == actual:
        return True
    if original.get("bounds") != "required":
        return False
    bounds = actual.get("bounds")
    return (isinstance(bounds, list) and len(bounds) == 2 and
            all(type(n) is int for n in bounds) and 0 <= bounds[0] <= bounds[1] <= 999 and
            dict(actual, bounds="required") == original)


def refines(field, original, actual):
    """Concrete facts stay fixed. A required field may only narrow its original domain."""
    if original == actual:
        return True
    if field == "role" and isinstance(original, dict) and original.get("binding") == "required":
        allowed = original["allowed"]
        if isinstance(actual, str):
            return actual in allowed
        return (isinstance(actual, dict) and actual.get("binding") == "required" and
                bool(actual.get("allowed")) and set(actual["allowed"]).issubset(allowed))
    if field == "source" and original.get("binding") == "required":
        return (actual.get("binding") == "positional" and type(actual.get("slot")) is int and
                actual["slot"] in (0, 1) and
                (original["event"] is None or actual.get("event") == original["event"]))
    if field == "conditions":
        return all(any(condition_refines(c, a) for a in actual) for c in original)
    return False


def differences(required, actual):
    return [k for k, v in required.items() if k not in actual or not refines(k, v, actual[k])]


def fragment_facts(kind, value):
    if kind == "join_gap":
        return {"role": {"binding":"required", "allowed":["join.0","join.1"]}}
    if kind in ("text", "integer"):
        return dict(term=value.casefold(), theory=kind, result=RESULT[kind])
    if kind == "how":
        return dict(result="expression")
    if kind == "effect":
        return dict(result="branch_consequence")
    if kind == "bounds":
        return dict(conditions=[interval(*value)])
    if kind == "source":
        return dict(source=source(value))
    if kind == "context":
        return dict(conditions=[dict(owner="consumer", relation="context", sign="positive",
                                     value=language.CONTEXTS[value])])
    return {kind:value}


def original_conflicts(parts, edits, reading):
    """Check local ownership at the edited span and constraints on the resulting obligation."""
    conflicts = []
    candidates = reading["candidates"] if reading["state"] in ("missing","unique") else []
    local = [(edit, edit_facts(edit)) for edit in edits]
    outcomes = [candidate_facts(c) for c in candidates]
    for kind, values in parts.values.items():
        if kind == "courtesy":
            continue
        for value, ref in zip(values, parts.grounds[kind]):
            required = fragment_facts(kind, value)
            for edit, contribution in local:
                if not overlaps(ref["span"], edit["span"]):
                    continue
                if differences(required, contribution):
                    conflicts.append(dict(existing=kind, value=value, evidence=ref, proposed=edit["id"]))
            # 0.53 cannot select a unique antecedent of this explicit choice.
            if kind in ("anaphor","antecedents","source_choice"):
                if candidates:
                    conflicts.append(dict(existing=kind, value=value, evidence=ref, fields=["source"]))
                continue
            for facts in outcomes:
                lost = differences(required, facts)
                if lost:
                    conflicts.append(dict(existing=kind, value=value, evidence=ref, fields=lost))
    for constraint, ref in parts.extra:
        if any(overlaps(ref["span"], e["span"]) for e in edits) or any(
                differences({"conditions":[constraint]}, c["obligation"]) for c in candidates):
            conflicts.append(dict(existing=constraint, evidence=ref))
    return conflicts


def overlaps(left, right):
    return max(left[0], right[0]) < min(left[1], right[1])


def decide(question, events, reply, journal, mode):
    base = frozen_read(question, events, reply)
    if mode == "C0":
        mode, journal = "C", []
    active = replay(journal)
    found = hits(question, events, active, mode)
    if not found:
        if base["state"] == "unique" and implicit_join(base["candidates"][0]):
            return dict(state="unsupported", reason="independent_join_position_required", candidates=[])
        return base
    trace = dict(matches=found, journal_sha256=digest(journal), frozen=base)
    try:
        edits = edits_for(found)
        require(mode != "B" or len(edits) == 1, "tied_whole_examples")
    except Invalid as exc:
        return dict(state="ambiguous", reason=str(exc), candidates=[], acquisition=trace)
    phrase, mapping = splice(question, edits)
    reading = frozen_read(phrase, events, reply)
    local = fragments(phrase, events)
    legacy = reading.get("route") == "frozen_language"
    residue = [] if legacy else original_coordinates(local.residue, question, mapping)
    collisions = original_conflicts(fragments(question, events), edits, reading)
    checks = [ownership(edit, c) for c in reading["candidates"] for edit in edits
              if reading["state"] in ("missing","unique")]
    trace.update(normalized=phrase, edits=edits, owner_checks=checks, original_conflicts=collisions,
                 coverage=dict(unbound=residue, complete=not residue, segments=mapping,
                               grammar="frozen_fullmatch" if legacy else "constituents"))
    mapped = original_coordinates(reading, question, mapping)
    # An unsolicited reply can mask the original reading in the public 0.53 response.
    # Recover its constraints before comparing the two interpretations.
    if base.get("reason") == "unsolicited_clarification":
        base = frozen_read(question, events, None)
        trace["before_reply"] = base
    if base["state"] == "unique":
        same = (reading["state"] == "unique" and
                base["candidates"][0]["obligation"] == reading["candidates"][0]["obligation"])
        if not same:
            return dict(state="ambiguous", reason="frozen_acquired_conflict",
                        candidates=base["candidates"]+mapped["candidates"], acquisition=trace)
    if base["state"] == "missing" and reading["state"] in ("missing", "unique"):
        prior, = base["candidates"]
        current, = mapped["candidates"]
        lost = differences(prior["obligation"], current["obligation"])
        if lost:
            collisions.append(dict(existing="partial_obligation", fields=lost, gap=base["gap"]))
    if base["state"] in ("unsupported", "ambiguous") and reading["state"] == "unique":
        return dict(state=base["state"], reason="unresolved_original_constraint",
                    candidates=base["candidates"], acquisition=trace)
    if collisions:
        trace["rejected_reading"] = mapped
        return dict(state="ambiguous", reason="original_relation_conflict", candidates=[], acquisition=trace)
    if residue and reading["state"] == "unique":
        return dict(state="unparsed", reason="uncovered_fragment", candidates=[], acquisition=trace)
    if reading["state"] == "unique":
        candidate, = reading["candidates"]
        domain = candidate["obligation"]["domain"]
        if implicit_join(candidate):
            return dict(state="unsupported", reason="independent_join_position_required",
                        candidates=[], acquisition=trace)
        if any(active[h["id"]]["scope"] not in ("*",domain) for h in found):
            return dict(state="unsupported", reason="scope_mismatch", candidates=[], acquisition=trace)
    if any(not (c["correct"] and c["grounded"]) for c in checks):
        return dict(state="unsupported", reason="unverified_owner", candidates=[], acquisition=trace)
    for candidate in mapped["candidates"]:
        for edit in edits:
            field = GRAMMAR[edit["name"]][0]
            candidate["grounds"][field].append(dict(from_="construction", event=edit["id"],
                                                    fingerprint=edit["fingerprint"], span=edit["span"]))
    mapped.update(acquisition=trace, route="whole_example" if mode == "B" else "acquired")
    return mapped
