"""Two-domain experiment. A scope owns at most one predicate and one argument group."""
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import frames as v1
from frames import APP, TIMER, span
from frames_v2 import scan, Part

VALUES = {"number","seconds","app"}
MODIFIERS = {"modal","desire","address","beneficiary","time","courtesy","vocative","subject"}


def regions(seq):
    """Strong breaks, then a connector between two predicates. Never split a measure on 'и'."""
    start = 0
    for end,t in enumerate(seq):
        if t[0] not in {".",";","!","?"} or end+1==len(seq) or seq[end+1][0] in v1.QUOTES.values():
            continue
        yield seq[start:end] if t[0]==";" and end>start else seq[start:end+1]
        start = end+1
    if seq[start:]:
        yield seq[start:]


def clauses(seq):
    heads = [i for i,t in enumerate(seq) if t[0] in v1.VERBS]
    start = 0
    for a,b in zip(heads,heads[1:]):
        cuts = [i for i in range(a+1,b) if seq[i][0] in {"и","а","но","или","либо"}]
        if not cuts:
            cuts = [i for i in range(a+1,b) if seq[i][0]==","]
        if len(cuts)==1:
            yield seq[start:cuts[0]]
            start = cuts[0]+1
    yield seq[start:]


def constituents(text,seq):
    ev = {}
    if seq[-1][0] in (".","!","?"):
        if seq[-1][0]=="?":
            ev["question_mark"] = span(seq[-1:])
        seq = seq[:-1]
    for n in (1,2):
        if len(seq)>n and seq[n][0]==":" and seq[n-1][0] in {
                "цитата","пример","скажи","повтори","произнеси","сказал","сказала",
                "написал","написала","спросил","спросила"}:
            ev["report"] = span(seq[:n+1])
            seq = seq[n+1:]
            break
    if len(seq)>1 and v1.QUOTES.get(seq[0][0])==seq[-1][0]:
        ev["quote"] = span(seq)
        seq = seq[1:-1]
        if seq and seq[-1][0] in (".","!","?"):
            seq = seq[:-1]
    parts = scan(seq)
    result = []
    for i,p in enumerate(parts):
        if p.kind=="comma":
            continue
        if p.kind=="unbound":
            word = text[p.ref[1]:p.ref[2]]
            if p.value in ("ты","вы") and i+1<len(parts) and parts[i+1].kind=="modal":
                finite = {"ты":("можешь","сможешь"),"вы":("можете","сможете")}
                if parts[i+1].value in finite[p.value]:
                    p = Part("subject",p.value,p.ref)
            elif ((not i or parts[i-1].kind=="comma") and i+1<len(parts) and parts[i+1].kind=="comma"
                  and word.istitle() and word.isalpha() and p.value not in
                  {"если","когда","завтра","потом","после","нет","стоп","ты","вы"}):
                p = Part("vocative",p.value,p.ref)
        result.append(p)
    return result,ev


def dependents(parts,text,errors):
    """Reduce unary operators right to left. Stop at an intervening head, comma or unknown."""
    bound = {}
    for i in reversed(range(len(parts))):
        p = parts[i]
        if p.kind not in ("prep","negative","contrast"):
            continue
        if i+1==len(parts) or text[p.ref[2]:parts[i+1].ref[1]].strip():
            errors.append("dangling_operator")
            continue
        j = i+1
        if p.kind=="contrast" and parts[j].kind=="negative":
            j = bound.get(j,j)
        if p.kind in ("negative","contrast") and parts[j].kind=="prep":
            j = bound.get(j,j)
        if p.kind in ("negative","contrast") and parts[j].kind=="object" and j+1<len(parts):
            if parts[j+1].kind=="app" and parts[j].value==APP:
                j += 1
        if (parts[j].kind in ({"seconds","number"} if p.kind=="prep" else VALUES)
                or p.kind=="negative" and j==i+1 and parts[j].kind=="head"):
            bound[i] = j
        else:
            errors.append("operator_scope")
    return bound


def arguments(parts,values,edges,errors,text):
    """License coordination and unit sharing only inside one typed argument group."""
    exclusions = {}
    joins = []
    for i,j in edges.items():
        p = parts[i]
        if p.kind=="contrast":
            joins.append((i,j))
        if (p.kind=="negative" and j in values) or p.value=="вместо":
            exclusions[j] = p.ref
    shared = {}
    if not joins and not exclusions and len(values)<=1:
        return shared,exclusions
    if len(joins)!=1 or len(values)!=2:
        errors.append("argument_scope")
        return shared,exclusions
    i,j = joins[0]
    a,b = values
    word = parts[i].value
    if word in ("или","либо"):
        errors.append("alternatives")
    elif len(exclusions)!=1:
        errors.append("ambiguous_contrast")
    if not (a<i<b and j==b or word=="вместо" and i==0 and j==a):
        errors.append("contrast_scope")
    if parts[a].kind=="number" and parts[b].kind=="seconds":
        lo,hi = parts[b].ref[1:]
        units = [t for t in v1.tokens(text) if lo<=t[1]<hi and t[0] in v1.UNITS]
        if len(units)==1:
            seconds = parts[a].value*v1.UNITS[units[0][0]]
            if seconds<=86400:
                shared[a] = (seconds,span(units))
    return shared,exclusions


def local(text,seq,single):
    parts,common = constituents(text,seq)
    errors,unbound = [],[]
    def find(*kinds):
        return [i for i,p in enumerate(parts) if p.kind in kinds]
    heads,objects,values = find("head"),find("object"),find(*VALUES)
    if len(heads)>1 or len(objects)>1 or len(values)>2:
        return [],["multiple_roles"],[]
    h = heads[0] if heads else None
    if h is None and (not single or not (objects or values)):
        return [],["fragment"],[span(seq)]
    if h is None:
        domains,form = (APP,TIMER),"nominal"
    else:
        domains,form = v1.VERBS[parts[h].value]
    # A head gets one typed slot. Incompatible fillers cannot be paired speculatively.
    types = {parts[o].value for o in objects}
    types.update(APP if parts[i].kind=="app" else TIMER for i in values)
    possible = types.intersection(domains) if types else set(domains)
    if len(types)>1 or len(possible)!=1:
        return [],["argument_type"],[]
    domain = next(iter(possible))
    anchor = parts[h if h is not None else (objects or values)[0]].ref
    for i,p in enumerate(parts):
        if p.kind=="unbound" or p.kind in MODIFIERS and p.kind in common:
            unbound.append(p.ref)
        elif p.kind in MODIFIERS:
            common[p.kind] = p.ref
    if unbound:
        errors.append("unbound_material")
        core = heads+objects+values
        if any(min(core)<i<max(core) or parts[i].value in v1.QUOTES
               or parts[i].value in v1.QUOTES.values() for i in find("unbound")):
            return [],errors,unbound
    edges = dependents(parts,text,errors)
    if len(find("negative"))>1 or len(find("contrast"))>1:
        errors.append("negation_scope")
    if any(parts[i].kind=="negative" and i not in edges for i in range(len(parts))):
        return [],errors,unbound
    neg = next((parts[i].ref for i,j in edges.items() if j==h),None)
    if neg and find("contrast"):
        errors.append("negation_scope")
    shared,exclusions = arguments(parts,values,edges,errors,text)
    modal,other = common.get("modal"),common.get("vocative")
    report = common.get("report") or common.get("quote")
    address = common.get("address") or common.get("subject")
    if other and address:
        errors.append("address_conflict")
    if "question_mark" in common and not (modal or report):
        errors.append("question_scope")
    if modal and (form!="infinitive" or modal[1]>anchor[1]):
        errors.append("modal_scope")
    if form=="infinitive" and not (modal or report or common.get("desire")):
        errors.append("unsupported_context")
    recipient = "other" if other else "unknown" if report and not address else "assistant"
    cue = common.get("courtesy") or address
    options = []
    for v in values or [None]:
        kind = parts[v].kind if v is not None else None
        ev = dict(common,operation=anchor,polarity=neg or anchor,
                  object=parts[objects[0]].ref if objects else parts[v].ref if kind=="app" else anchor,
                  addressee=other or address or report or modal or anchor)
        hole = None
        if kind:
            value = parts[v].value
            ev[kind] = parts[v].ref
            if v in shared:
                value,ev["shared_unit"] = shared[v]
                kind,ev["seconds"] = "seconds",ev["number"]
            elif kind=="number":
                hole = "ask_unit"
            for i,j in edges.items():
                if j==v and parts[i].kind=="prep":
                    ev["preposition"] = parts[i].ref
                if parts[i].kind=="contrast":
                    ev["contrast"] = parts[i].ref
            if v in exclusions:
                ev["exclusion"] = exclusions[v]
        else:
            value = None
            hole = "ask_target" if domain==APP else "ask_duration"
        if domain==TIMER and not objects and (h is None or len(domains)>1 or
                not parts[h].value.startswith(("засе","отсчит")) and "preposition" not in ev):
            errors.append("implicit_object")
        if hole and (neg or find("contrast")):
            errors.append("missing_scope")
        weak = "desire" in common or (h is None and not cue and
               not (domain==TIMER and objects and "preposition" in ev))
        act = "clarify" if hole else "request"
        acts = ["mention"] if report or other else ["negate"] if neg else [act,"mention"] if weak else [act]
        bindings = {k:"operation" for k in ev if k in MODIFIERS or k in ("quote","report","object")}
        bindings["addressee"] = next((k for k in ("vocative","address","subject","report","quote","modal")
                                     if k in ev),"operation")
        if "subject" in ev:
            bindings["subject"] = "modal"
        if kind:
            bindings[kind] = "object"
        if neg:
            bindings["polarity"] = "operation"
        for k in ("exclusion","preposition","shared_unit"):
            if k in ev:
                bindings[k] = kind
        if v in shared:
            bindings["number"] = kind
        for code in (value if kind=="app" else [value]):
            for act in acts:
                evidence = dict(ev,act=report or other or neg or modal or common.get("desire")
                                or (cue if h is None else None) or anchor)
                if act=="clarify":
                    evidence["question"] = ev.get("number",ev["object"])
                options.append(dict(act=act,operation=domain,implicit=h is None,bindings=bindings,
                    object="application" if domain==APP else "timer",
                    arguments={kind:code} if kind else {},polarity="negative" if neg else "positive",
                    addressee="unknown" if weak and act=="mention" and not (report or other) else recipient,
                    question=hole if act=="clarify" else None,excluded=v in exclusions,evidence=evidence))
    if len(values)==2 and len({tuple(c["arguments"].items()) for c in options})!=2:
        errors.append("incompatible_values")
    return options,list(dict.fromkeys(errors)),unbound


def supported(candidate,scope):
    """Check that the asserted dependencies terminate at this predicate, with local witnesses."""
    ev,links = candidate["evidence"],candidate["bindings"]
    if not all(t=="text" and scope[1]<=a<b<=scope[2] for t,a,b in ev.values()):
        return False
    needed = {"object","addressee",*candidate["arguments"]}
    if candidate["polarity"]=="negative":
        needed.add("polarity")
    if candidate["excluded"]:
        needed.add("exclusion")
    if not needed<=links.keys() or ev.get(links["addressee"])!=ev["addressee"]:
        return False
    for role in links:
        seen = set()
        while role!="operation":
            if role in seen or role not in ev or role not in links:
                return False
            seen.add(role)
            role = links[role]
    return True


def analyze(text):
    seq = v1.tokens(text)
    if not seq or len(seq)>128:
        return dict(v1.unknown("budget"),scopes=[],blockers=["budget"],unbound=[])
    groups = [part for sentence in regions(seq) for part in clauses(sentence)]
    if len(groups)>8 or sum(len(scan(g)) for g in groups)>48:
        return dict(v1.unknown("budget"),scopes=[],blockers=["budget"],unbound=[])
    blockers = ["multiple_scopes"] if len(groups)>1 else []
    scopes,options,residue = [],[],[]
    for i,group in enumerate(groups):
        scope = span(group)
        candidates,errors,unbound = local(text,group,len(groups)==1)
        if not all(supported(c,scope) for c in candidates):
            errors.append("missing_link")
        scopes.append(dict(span=scope,issues=errors))
        blockers.extend(errors)
        residue.extend(unbound)
        for c in candidates:
            c["scope"] = i
            c["linked"] = not set(errors).difference({"alternatives","question_scope"})
            options.append(c)
    live = [i for i,c in enumerate(options) if not c["excluded"]]
    if len(live)!=1:
        blockers.append("conflict" if live else "no_binding")
    if blockers:
        result = v1.unknown(blockers[0],options)
    else:
        index = live[0]
        result = dict(act=options[index]["act"],selected=index,reason="local",candidates=options)
    result.update(scopes=scopes,blockers=list(dict.fromkeys(blockers)),unbound=residue)
    return result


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
