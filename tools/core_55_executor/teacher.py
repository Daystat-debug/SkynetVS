"""Content-based teacher for a declarative, external bank. One sealed process per request."""
import json
import re
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS/"core_55"), str(TOOLS/"core_54"), str(TOOLS/"core_53")]
from semantic_process import seal
from acquisition import GRAMMAR, demonstration
from dialogue import regression_on_witness
from wire import fields, require, text, teacher_shape


SLOT = re.compile(r"\{int:([a-z][a-z0-9_]*)\}")


def gloss_for(surface, template, quote):
    """Literal whole-quote match with optional named decimal fillers."""
    pieces = []
    end = 0
    names = []
    for match in SLOT.finditer(surface):
        name = match[1]
        require(name not in names,"duplicate teacher slot")
        pieces += [re.escape(surface[end:match.start()]), f"(?P<{name}>[0-9]+)"]
        end = match.end()
        names.append(name)
    pieces.append(re.escape(surface[end:]))
    tokens = re.findall(r"\{([a-z][a-z0-9_]*)\}",template)
    require(set(tokens)<=set(names),"unknown gloss slot")
    match = re.fullmatch("".join(pieces),quote)
    if match is None:
        return None
    return re.sub(r"\{([a-z][a-z0-9_]*)\}",lambda m:match[m[1]],template)


def validate(bank):
    fields(bank, "lessons", "clarifications")
    require(isinstance(bank["lessons"],list) and isinstance(bank["clarifications"],dict),"invalid teacher bank")
    seen = set()
    for lesson in bank["lessons"]:
        fields(lesson, "glosses", "scope", "positive", "negative", "accept",
               *(["confirmation_scope"] if "confirmation_scope" in lesson else []))
        text(lesson.get("confirmation_scope",lesson["scope"]),128)
        text(lesson["scope"], 128)
        for quote, gloss in lesson["glosses"].items():
            text(quote, 512)
            text(gloss, 128)
            require(quote not in seen, "overlapping teacher quotes")
            gloss_for(quote,gloss,"")
            seen.add(quote)
        for kind in ("positive", "negative"):
            require(isinstance(lesson[kind], list), "witness list required")
            for demo in lesson[kind]:
                teacher_shape(dict(ticket="validation", action=kind, demo=demo))
                demonstration(demo)
        rule = lesson["accept"]
        if rule is not None:
            fields(rule, "name", "bindings", "pattern")
            require(rule["name"] in GRAMMAR and isinstance(rule["bindings"], list)
                    and all(type(i) is int and i >= 0 for i in rule["bindings"]), "invalid local admission")
            for kind, value in rule["pattern"]:
                require(isinstance(kind,str) and (isinstance(value,(int,str)) if kind=="literal" else value is None),
                        "invalid local pattern")
    for gap, value in bank["clarifications"].items():
        text(gap,128)
        text(value,128)


def fillers(demo):
    tokens, part, _, _ = demonstration(demo)
    return {i:tokens[j].value for i,j in enumerate(part) if tokens[j].kind != "literal"}


def respond(bank, request, history):
    kind = request["kind"]
    answer = dict(action="decline", ticket=request["ticket"])
    if kind == "clarify":
        value = bank["clarifications"].get(request["gap"])
        return dict(answer,action=kind,value=value) if value else answer
    quote = request.get("quote") if kind=="explain" else next(
        (turn["request"]["quote"] for turn in history if turn["answer"]["action"]=="explain"), None)
    matches = [(row, gloss) for row in bank["lessons"] for surface,template in row["glosses"].items()
               if quote is not None and (gloss := gloss_for(surface,template,quote)) is not None]
    if len(matches)!=1:
        return answer
    lesson,gloss = matches[0]
    if kind=="explain":
        return dict(answer,action=kind,explanation=gloss,scope=lesson["scope"])
    if kind in ("positive","negative"):
        shown = [t["answer"]["demo"] for t in history if t["answer"]["action"]==kind]
        available = [d for d in lesson[kind] if d not in shown]
        previous = [fillers(d) for d in shown]
        def rank(demo):
            values = fillers(demo)
            separated = sum(a in values and b in values and values[a]!=values[b]
                            for a,b in request.get("distinct_positions", []))
            requested = sum(v["position"] in values and values[v["position"]]!=v["previous"]
                            for v in request.get("vary", []))
            novel = sum(all(old.get(i)!=v for old in previous) for i,v in values.items()) if previous else 0
            return separated, requested, novel
        if available:
            return dict(answer,action=kind,demo=max(available,key=rank))
    if kind=="confirm" and lesson["accept"] is not None:
        proposal = request["proposal"]
        rule = proposal["rule"]
        if proposal["confirm"]["replaces"] is not None:
            return answer
        if all(rule[k]==v for k,v in lesson["accept"].items()):
            scope = lesson.get("confirmation_scope",lesson["scope"])
            if proposal["event"]["scope"]!=scope:
                return dict(answer,action="amend",scope=scope,replaces=None)
            return dict(answer,action=kind,token=proposal["token"],fingerprint=proposal["confirm"]["fingerprint"])
        delivered = [t["answer"]["demo"] for t in history if "demo" in t["answer"]]
        for action in ("positive","negative"):
            for demo in lesson[action]:
                if demo not in delivered and not regression_on_witness(rule,demo,action=="positive"):
                    return dict(answer,action=action,demo=demo)
    return answer


if __name__=="__main__":
    bank = json.loads(Path(sys.argv[1]).read_bytes())
    sys.addaudithook(seal)
    message = json.loads(sys.stdin.buffer.read())
    fields(message,"request","history")
    answer = respond(bank,**message)
    teacher_shape(answer)
    sys.stdout.buffer.write(json.dumps(answer,ensure_ascii=False,sort_keys=True).encode("utf-8"))
