"""Pure Core excerpts from bbd952d9ad15e7c6a5d47d9151f13591260549bc.
Keep independent of archive imports and all execution modules.
"""
import hashlib
import json

# tools/core_53/reader.py
def cite(text, start, end, origin="question"):
    return dict(from_=origin, span=[start, end], quote=text[start:end])


def rule(name):
    return dict(from_="contract", rule=name)


def learned(event, text):
    return dict(from_="lesson", event=event, span=[0,len(text)], quote=text)


def candidate(ob, words, evidence):
    return dict(obligation=ob, wording=words, grounds=evidence)


# tools/core_54/acquisition.py
def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


# tools/core_55/dialogue.py
LIMIT = 6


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
