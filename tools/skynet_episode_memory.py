"""Lab-only scoped terminology from witnessed dialogues. The store never supplies a locator."""
from collections import defaultdict
import json
import re
from time import monotonic

import skynet_dialogue as dialog

words = dialog.choice.words
LIMIT = 64
PROFILE = "core22.synthetic.git-head.five"
# Deliberately narrow: the entire remainder is the subject. No dropping qualifiers or negation.
FRAMES = {s:k for k,s in dialog.OPS.items()}
FRAMES.update({"Где":"site", "Где возникает":"site", "Где появляется":"site",
               "В каком месте":"site", "Когда":"condition", "При каком условии":"condition"})


def subject(question):
    plain = question.strip().rstrip(".?!")
    if not re.fullmatch(r"[\w\s]+",plain) or "_" in plain:
        return None,()
    seq = words(plain)
    for prefix,kind in sorted(FRAMES.items(),key=lambda item:-len(words(item[0]))):
        frame = words(prefix)
        if seq[:len(frame)] == frame and seq[len(frame):]:
            return kind,seq[len(frame):]
    return None,()


def translate(seq, lexicon):
    output, used = [], []
    while seq:
        hits = [term for term in lexicon if seq[:len(term)] == term]
        if len(hits)>1:
            return None,used,"overlapping_terms"
        if hits:
            term = hits[0]
            replacements = lexicon[term]
            if len(replacements)!=1:
                return None,used,"conflicting_or_stale_term"
            output.extend(next(iter(replacements)))
            used.append(term)
            seq = seq[len(term):]
        else:
            output.append(seq[0])
            seq = seq[1:]
    return tuple(output),used,None


class Store:
    """The lab owns this SQLite connection and file. No import of external transcripts."""
    def __init__(self, db):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS episodes (id TEXT PRIMARY KEY, body TEXT NOT NULL)")

    def records(self):
        return [json.loads(body) for (body,) in self.db.execute("SELECT body FROM episodes ORDER BY rowid")]

    def append(self, event):
        with self.db:
            if self.db.execute("SELECT count(*) FROM episodes").fetchone()[0] >= LIMIT:
                raise ValueError("episode_budget")
            self.db.execute("INSERT INTO episodes VALUES (?,?)",(event["id"],json.dumps(event,ensure_ascii=False)))


def acquire(store, episode, session, reply, *, reaffirm=None, terms=(), correct=()):
    """Consume a real pending dialogue. Neither a gold target nor an evaluator enters admission."""
    prompt = session.public_prompt()
    event = dict(id=episode,profile=PROFILE,question=session.original,prompt=prompt,reply=reply,
                 intent=None,site_ref=None,terms=[],correct=[],snapshot=session.first["snapshot"])
    if prompt is None:
        event["admission"]="no_confirmation"
        store.append(event)
        return event,session.first
    answer, reason, _ = session.resume(reply)
    event.update(outcome=reason,state=answer["state"],reaffirm=reaffirm,
                 requested_conventions=list(terms),requested_corrections=list(correct))
    idx = prompt["part"]
    label = None
    if prompt["axis"]=="object" and reason=="explicit_choice":
        selected = session.pending["shown"][int(reply.strip()[1:])-1]
        label = session.cards[selected][0]
    elif prompt["axis"]=="object" and reason=="interpreted_reply" and reaffirm in prompt["options"]:
        # Second, explicit confirmation of the full visible object after a free reply.
        label = reaffirm
    if label is not None:
        event["intent"] = dict(part=idx,label=label,confirmed_by="visible_choice" if reason=="explicit_choice" else "separate_confirmation")
    part = answer["parts"][idx] if idx<len(answer["parts"]) else {}
    obj = part.get("object") or {}
    coord = (obj.get("owner"),obj.get("path"),obj.get("line"))
    if reason=="interpreted_reply":
        event["free_reply_hypotheses"] = [c[0] for c in session.cards if c[1:]==coord]
    cards = [c for c in session.cards if c[0]==label and c[1:]==coord]
    sites = [ref for c in part.get("claims",[]) if c["kind"]=="site" for ref in c["refs"]
             if ref["path"]==coord[1] and ref["start"]<=coord[2]<=ref["end"]]
    if cards and sites and answer["snapshot"]==event["snapshot"]:
        # resume has already verified the whole packet. Recheck at the admission boundary.
        src,_ = dialog.loop.read_head(session.root)
        dialog.loop.head_current(src)
        if src.commit==event["snapshot"]:
            dialog.loop.host.checked_item(src,sites[0])
            dialog.loop.head_current(src)
            event.update(site_ref=sites[0],anchor=list(cards[0][:3]))
    event["admission"] = "episode_only" if label is not None else "unconfirmed"
    if event["site_ref"] and terms:
        kind,description = subject(session.first["parts"][idx]["text"])
        lex = defaultdict(set)
        for alias,feature in terms:
            key,value = words(alias),words(feature)
            if (key and value and all(re.fullmatch(r"[^\W_]+(?: [^\W_]+)*",s) for s in (alias,feature,label))
                    and dialog.choice.contains(description,key) and dialog.choice.contains(words(label),value)):
                lex[key].add(value)
        translated,used,error = translate(description,lex)
        if (kind and not error and len(lex)==len(terms)<=4 and set(used)==set(lex) and translated==words(label)):
            event["terms"] = list(terms)
            history = {e["id"]:e for e in store.records()}
            for old,alias in correct:
                if old not in history or not any(words(a)==words(alias) for a,_ in history[old]["terms"]) or words(alias) not in lex:
                    raise ValueError("invalid_supersession")
            event.update(admission="scoped_convention",correct=list(correct))
    store.append(event)
    return event,answer


def nominate(events, session, policy):
    """Return a visible current menu index, never a stored proof or past operation."""
    log = dict(used=[],reason="no_object_prompt")
    req = session.pending
    if not req or req["axis"]!="object":
        return None,log
    part = session.first["parts"][req["part"]]
    kind,description = subject(part["text"])
    if not kind or dialog.goals.quoted(part["text"]) or kind!=part["kind"]:
        return None,dict(log,reason="unconfirmed_requirement_or_literal")
    records = [e for e in events if e["profile"]==PROFILE and e["admission"]=="scoped_convention"]
    revoked = {(old,words(a)) for e in records for old,a in e["correct"]}
    live = {tuple(c[:3]) for c in session.cards}
    terms,support = defaultdict(set),defaultdict(list)
    for e in records:
        for alias,value in e["terms"]:
            k = words(alias)
            if (e["id"],k) in revoked:
                continue
            terms[k].add(words(value))
            if tuple(e["anchor"]) in live:
                support[k].append(e["id"])
    if policy=="exact":
        matches = [e for e in records if e["question"]==session.original and
                   all((e["id"],words(a)) not in revoked for a,_ in e["terms"])]
        if not matches:
            return None,dict(log,reason="no_exact_episode")
        if any(len(terms[words(a)])!=1 for e in matches for a,_ in e["terms"]):
            return None,dict(log,reason="conflicting_or_stale_term")
        anchors = {tuple(e["anchor"]) for e in matches}
        if len(anchors)!=1 or not anchors.issubset(live):
            return None,dict(log,reason="stale_or_conflicting_exact")
        candidates = [i for i,c in enumerate(session.cards) if c[:3] in anchors]
        ids = [e["id"] for e in matches]
    elif policy=="terms":
        return term_nomination(description,terms,support,session,req,kind,log)
    else:
        raise ValueError("unknown memory policy")
    return visible(candidates,ids,session,req,kind,log)


def term_nomination(description,terms,support,session,req,kind,log):
    label,used,error = translate(description,terms)
    if error or not used or any(not support[k] for k in used):
        return None,dict(log,reason=error or ("stale_source_anchor" if used else "no_applicable_experience"))
    ids = sorted({episode for k in used for episode in support[k]})
    candidates = [i for i,card in enumerate(session.cards) if words(card[0])==label]
    if any(not re.fullmatch(r"[^\W_]+(?: [^\W_]+)*",session.cards[i][0]) for i in candidates):
        return None,dict(log,reason="unsupported_source_notation")
    return visible(candidates,ids,session,req,kind,log)


def visible(candidates,ids,session,req,kind,log):
    log.update(used=ids)
    if len(candidates)!=1 or candidates[0] not in req["shown"]:
        return None,dict(log,reason="missing_or_ambiguous_live_option")
    candidate = candidates[0]
    return req["shown"].index(candidate),dict(log,reason="current_unique_option",kind=kind,
                                             candidate=list(session.cards[candidate]))


def apply(store, session, policy):
    start = monotonic()
    index,log = nominate(store.records(),session,policy)
    if index is None:
        return session.first,log,0
    # Same one-shot continuation as 0.21. The origin of the choice is memory, not the user.
    out,reason,steps = session.resume("#"+str(index+1))
    log["continuation"] = reason
    if monotonic()-start >= dialog.loop.TIME_LIMIT:
        return dict(state="failed",reason="deadline",parts=[],steps=steps,snapshot=None),log,steps
    if out["state"]=="failed":
        return out,log,steps
    part = out["parts"][session.pending["part"]] if len(out["parts"])>session.pending["part"] else {}
    obj = part.get("object") or {}
    if (reason!="explicit_choice" or part.get("kind")!=log["kind"] or
            [obj.get("owner"),obj.get("path"),obj.get("line")]!=log["candidate"][1:]):
        log["reason"]="recollection_mismatch"
        return session.first,log,steps
    out["interpretation"] = dict(profile=PROFILE,origin="scoped_convention",episodes=log["used"],
                                 original=session.original,label=log["candidate"][0],runtime_observed=False)
    return out,log,steps
