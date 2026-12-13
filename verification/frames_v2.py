"""Frames v2. Typed constituents, attachment and independent speech-act evidence."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import frames as v1
from frames import APP, TIMER, span, words, duration, quantity, UNITS


@dataclass(frozen=True)
class Part:
    kind: str
    value: object
    ref: list


# Each entry licenses a constituent, never a complete directive.
ROLES = {
    "object": {"таймер":TIMER,"отсчет":TIMER,"программу":APP,"приложение":APP},
    "modal": {"можешь","можете","сможешь","сможете","можно","прошу","прошу тебя","прошу вас"},
    "courtesy": {"пожалуйста","будь добр","будь добра","будьте добры"},
    "beneficiary": {"мне","для меня"},
    "time": {"сейчас","сразу","прямо сейчас"},
    "desire": {"мне бы","хочу","нужен","нужна","хотелось бы"},
    "address": {"скайнет","помощник"},
    "contrast": {"а","или","либо","вместо"},
    "negative": {"не"},
    "prep": {"на"},
}
SCALES = {"полчаса":1800,"полминуты":30,"четверть часа":900,"полторы минуты":90,"полтора часа":5400}


def scan(seq):
    """Longest typed span at each offset. Retain every unlicensed fragment."""
    parts = []
    i = 0
    while i<len(seq):
        word = seq[i][0]
        if word in v1.VERBS:
            parts.append(Part("head",word,span(seq[i:i+1])))
            i += 1
            continue
        for j in range(min(len(seq),i+16),i,-1):
            segment = seq[i:j]
            key = words(segment)
            role = next((k for k,forms in ROLES.items() if key in forms),None)
            if role:
                kind,value = role,ROLES[role][key] if role=="object" else key
            elif key in v1.ALIASES:
                kind,value = "app",sorted(v1.ALIASES[key])
            elif (parts and parts[-1].value=="вместо" and key.endswith("а") and key[:-1] in v1.ALIASES):
                kind,value = "app",sorted(v1.ALIASES[key[:-1]])
            elif (seconds:=SCALES.get(key) or duration(key)):
                kind,value = "seconds",seconds
            elif (number:=quantity(key)) and 1<=number<=86400:
                kind,value = "number",number
            elif j==i+1:
                kind,value = ("comma" if key=="," else "unbound"),key
            else:
                continue
            parts.append(Part(kind,value,span(segment)))
            i = j
            break
    return parts


def scope(text):
    seq = v1.tokens(text)
    evidence = {}
    if seq and seq[-1][0] in (".","!","?"):
        if seq[-1][0]=="?":
            evidence["question_mark"] = span(seq[-1:])
        seq = seq[:-1]
    for n in (1,2):
        if len(seq)>n and seq[n][0]==":" and seq[n-1][0] in {
                "цитата","пример","скажи","повтори","произнеси","сказал","сказала",
                "написал","написала","спросил","спросила"}:
            evidence["report"] = span(seq[:n+1])
            seq = seq[n+1:]
            break
    if len(seq)>1 and v1.QUOTES.get(seq[0][0])==seq[-1][0]:
        evidence["quote"] = span(seq)
        seq = seq[1:-1]
        if seq and seq[-1][0] in (".","!","?"):
            seq = seq[:-1]
    parts = scan(seq)
    if (len(parts)>2 and parts[0].kind=="unbound" and parts[1].kind=="comma"
            and seq[0][0].isalpha() and text[seq[0][1]].isupper()
            and seq[0][0] not in {"если","когда","завтра","потом","после","нет","стоп"}):
        evidence["vocative"] = parts[0].ref
        parts = parts[2:]
    return [p for p in parts if p.kind!="comma"],evidence


def attachments(parts):
    """Attach operators locally before binding values to the head across modifiers."""
    links,unresolved = [],[]
    # A link points from an operator to a specific constituent. Indices never shift.
    for i,p in enumerate(parts):
        if p.kind not in ("negative","prep","contrast"):
            continue
        j = i+1
        if p.kind=="contrast" and j<len(parts) and parts[j].kind=="negative":
            j += 1
        if p.kind!="prep" and j<len(parts) and parts[j].kind=="prep":
            j += 1
        if p.kind!="prep" and j<len(parts) and parts[j].kind=="object":
            j += 1
        kinds = {"seconds","number"} if p.kind=="prep" else {"seconds","number","app"}
        if p.kind=="negative":
            kinds.add("head")
        if j==len(parts) or parts[j].kind not in kinds:
            unresolved.append(p.ref)
        else:
            links.append((i,j))
    return links,unresolved


def analyze(text):
    parts,scope_ev = scope(text)
    if len(parts)>48:
        return v1.unknown("budget")
    def find(*kinds):
        return [i for i,p in enumerate(parts) if p.kind in kinds]
    heads,objects,values = find("head"),find("object"),find("seconds","number","app")
    links,residue = attachments(parts)
    residue.extend(parts[i].ref for i in find("unbound"))
    modifiers = {}
    for i in find("beneficiary","time","courtesy","modal","desire","address"):
        p = parts[i]
        if p.kind in modifiers:
            residue.append(p.ref)
        else:
            modifiers[p.kind] = p.ref
    common = dict(scope_ev,**modifiers)
    report = scope_ev.get("report") or scope_ev.get("quote")
    other = scope_ev.get("vocative")
    recipient = "other" if other else "unknown" if report and "address" not in modifiers else "assistant"
    reasons = []
    if residue:
        reasons.append("unbound_material")
    if len(heads)>1 or len(objects)>1 or (other and "address" in modifiers):
        reasons.append("multiple_roles")
    if "question_mark" in scope_ev and not (report or "modal" in modifiers):
        reasons.append("question_scope")
    negative = {j:parts[i].ref for i,j in links if parts[i].kind=="negative"}
    contrast = [(i,j) for i,j in links if parts[i].kind=="contrast"]
    exclusions = {j:r for j,r in negative.items() if j in values}
    for i,j in contrast:
        if parts[i].value=="вместо":
            exclusions[j] = parts[i].ref
    if (len(find("negative"))>1 or len(contrast)>1 or
            (exclusions and (len(contrast)!=1 or len(values)!=2 or len(exclusions)!=1))):
        reasons.append("negation_scope")
    if contrast:
        i,j = contrast[0]
        common["contrast"] = parts[i].ref
        if (len(values)!=2 or not values[0]<i<values[1] or j!=values[1]
                or parts[i].value in ("или","либо") or not exclusions):
            reasons.append("alternatives")
    elif len(values)>1:
        reasons.append("multiple_values")
    if exclusions:
        common["exclusion"] = next(iter(exclusions.values()))
    if len(values)>2 or len(heads)>2:
        return v1.unknown("budget")

    # Shared units may only flow left from an explicit single unit across a contrast.
    measures = {}
    if len(values)==2 and contrast:
        a,b = values
        if parts[a].kind=="number" and parts[b].kind=="seconds":
            _,lo,hi = parts[b].ref
            units = [t for t in v1.tokens(text) if lo<=t[1]<hi and t[0] in UNITS]
            if len(units)==1:
                seconds = parts[a].value*UNITS[units[0][0]]
                if seconds<=86400:
                    measures[a] = (seconds,span(units))
    options = []
    for h in heads or [None]:
        implicit = h is None
        if implicit:
            if not (objects or values):
                continue
            anchor = parts[(objects or values)[0]].ref
            domains,form = (APP,TIMER),"nominal"
        else:
            anchor = parts[h].ref
            domains,form = v1.VERBS[parts[h].value]
        modal = modifiers.get("modal")
        if modal and (form!="infinitive" or modal[1]>anchor[1]):
            reasons.append("modal_scope")
        if form=="infinitive" and not (modal or report or modifiers.get("desire")):
            reasons.append("unsupported_context")
        neg = negative.get(h)
        if neg and contrast:
            reasons.append("negation_scope")
        for domain in domains:
            if any(parts[o].value!=domain for o in objects):
                continue
            for v in values or [None]:
                kind = parts[v].kind if v is not None else None
                if kind and (kind=="app")!=(domain==APP):
                    continue
                ev = dict(common,operation=anchor,polarity=neg or anchor,
                          object=parts[objects[0]].ref if objects else parts[v].ref if kind=="app" else anchor,
                          addressee=other or modifiers.get("address") or report or modal or anchor)
                val,hole = None,None
                if kind:
                    val = parts[v].value
                    ev[kind] = parts[v].ref
                    if v in measures:
                        val,ev["shared_unit"] = measures[v]
                        kind = "seconds"
                        ev["seconds"] = parts[v].ref
                    elif kind=="number":
                        hole = "ask_unit"
                    for i,j in links:
                        if j==v and parts[i].kind=="prep":
                            ev["preposition"] = parts[i].ref
                else:
                    hole = "ask_target" if domain==APP else "ask_duration"
                if domain==TIMER and not objects:
                    # A duration can limit another activity. A shared verb cannot supply the missing timer.
                    if implicit or len(domains)>1 or (not parts[h].value.startswith(("засе","отсчит"))
                                                      and "preposition" not in ev):
                        reasons.append("implicit_object")
                if hole and (neg or contrast or not kind and not objects and implicit):
                    reasons.append("missing_scope")
                cue = modifiers.get("courtesy") or modifiers.get("address")
                weak = "desire" in modifiers or (implicit and not cue and
                       not (domain==TIMER and objects and "preposition" in ev))
                if report or other:
                    acts = ["mention"]
                elif neg:
                    acts = ["negate"]
                elif weak:
                    acts = ["clarify" if hole else "request","mention"]
                else:
                    acts = ["clarify" if hole else "request"]
                for value in (val if kind=="app" else [val]):
                    for act in acts:
                        evidence = dict(ev,act=report or other or neg or modal or modifiers.get("desire")
                                        or (cue if implicit else None) or anchor)
                        if act=="clarify":
                            evidence["question"] = ev.get("number",ev["object"])
                        # Edges refer to named evidence spans within this particular reading.
                        bindings = {k:"operation" for k in modifiers}
                        bindings["object"] = "operation"
                        if kind:
                            bindings[kind] = "object"
                        if "shared_unit" in ev:
                            bindings.update(shared_unit="seconds",number="seconds")
                        if "preposition" in ev:
                            bindings["preposition"] = kind
                        if neg:
                            bindings["polarity"] = "operation"
                        if v in exclusions:
                            bindings["exclusion"] = kind
                        options.append(dict(act=act,operation=domain,implicit=implicit,bindings=bindings,
                            object="application" if domain==APP else "timer",
                            arguments={kind:value} if kind else {},polarity="negative" if neg else "positive",
                            addressee="unknown" if weak and act=="mention" and not (report or other) else recipient,
                            question=hole if act=="clarify" else None,excluded=v in exclusions,evidence=evidence))
    if len(values)==2 and (len({c["operation"] for c in options})!=1 or
            len({tuple(c["arguments"].items()) for c in options})!=2):
        reasons.append("incompatible_values")
    live = [i for i,c in enumerate(options) if not c["excluded"]]
    if not reasons and len(live)==1:
        index = live[0]
        out = dict(act=options[index]["act"],selected=index,reason="composed",candidates=options)
    else:
        out = v1.unknown(reasons[0] if reasons else "conflict" if live else "no_binding",options)
    out["unbound"] = residue
    out["blockers"] = list(dict.fromkeys(reasons))
    out["links"] = [dict(kind=parts[i].kind,source=parts[i].ref,target=parts[j].ref) for i,j in links]
    return out


def read(item,model):
    # The classifier is an observation after the decision. No rank enters analyze or fill.
    result = analyze(item["text"])
    if "reply" in item:
        result["answer"] = (v1.fill(result["candidates"][result["selected"]],item["reply"])
                            if result["act"]=="clarify" else None)
    rank = model.rank(item["text"])[:3] if model else []
    result["rank"] = [[k,round(v,7)] for k,v in rank]
    return result


if __name__=="__main__":
    model = None
    if sys.argv[1]=="on":
        from skynet.classifier import Classifier
        data = Path(sys.argv[2]).read_bytes()
        if sha256(data).hexdigest()!=json.loads((v1.SRC/"skynet/resources.json").read_bytes())["nlu"]["sha256"]:
            raise ValueError("model pin")
        model = Classifier(data)
    elif sys.argv[1]!="off" or len(sys.argv)!=2:
        raise ValueError("mode")
    allowed = {"skynet","skynet.targets","skynet.temporal","skynet.intents","skynet.knowledge",
               "skynet.kernel","skynet.kernel.language","skynet.civil"}
    if model:
        allowed.add("skynet.classifier")
    if any(k.startswith("skynet") and k not in allowed for k in sys.modules):
        raise RuntimeError("unexpected dependency")
    sys.addaudithook(v1.seal)
    payload = json.loads(sys.stdin.buffer.read())
    sys.stdout.buffer.write(json.dumps([read(item,model) for item in payload],ensure_ascii=False).encode())
