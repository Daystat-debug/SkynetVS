"""A3. One isolated dialogue. Output is a proposal, never a capability."""
from .semantics import Frame, read, resolve
from .ranking import predict


def proposal(item, method, raw, model):
    r = read(item["text"], item["mode"])
    if any(read(x, item["mode"]).frame != r.frame for x in item["variants"]):
        r = type(r)(Frame("conflict"), r.words, r.spans)
    frame, aux, clear = r.frame, {}, True
    if method == "structured":
        frame, bio, bucket = predict(r, model)
        prob = model["buckets"][bucket]["probability"]
        aux = dict(bio=bio, bucket=bucket, probability=prob)
        clear = prob >= model["threshold"]
    elif method == "classifier":
        label, score = raw
        aux = dict(label=label, confidence=score)
        if frame.skill:
            frame = Frame(frame.act, label, frame.target, frame.exclude, frame.hole)
        clear = score >= .35
    elif method != "rules":
        raise ValueError(method)
    return r, frame, clear, aux


def interpret(item, method="rules", raw=None, model=None):
    r, frame, clear, aux = proposal(item, method, raw, model)
    record = dict(frame=frame.fields(), spans=r.spans, candidates=r.choices, aux=aux,
                  question="", resolved=None, effect=None)
    # A model cannot grant itself an action by changing a binding, exclusion or veto.
    if frame.act != "request" or not clear or frame != r.frame:
        return record
    if frame.hole:
        record["question"] = frame.hole
        frame = resolve(r, item["reply"])
        if not frame:
            return record
        record["resolved"] = frame.fields()
    record["effect"] = [frame.skill, frame.target]
    return record
