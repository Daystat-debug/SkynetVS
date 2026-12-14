"""Schema-driven fork of v3 local composition. Only text and optional replies enter here."""
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import frames as v1
from frames import APP, TIMER, span
from frames_v2 import scan, Part, ROLES
from frames_v3 import MODIFIERS, arguments, constituents, dependents, regions, supported
from frame_schemas import SCHEMAS, SLOTS, VERBS


def surface(seq):
    """Quote depth before each token. A mismatched close never releases a command."""
    stack, depth = [], []
    for i,(word,a,b) in enumerate(seq):
        depth.append(len(stack))
        if (word=="'" and 0<i<len(seq)-1 and seq[i-1][2]==a and seq[i+1][1]==b
                and seq[i-1][0].isalnum() and seq[i+1][0].isalnum()):
            continue
        if stack and word==stack[-1]:
            stack.pop()
        elif word in v1.QUOTES:
            stack.append(v1.QUOTES[word])
        elif word in v1.QUOTES.values():
            return None
    return None if stack else depth


def boundaries(text,seq,depth,start,end):
    """Conservative ambiguity checks outside quoted material, before hiding any tokens."""
    visible = [i for i in range(start,end) if depth[i]==depth[start]]
    for i in visible:
        word = seq[i][0]
        if word in ("или","либо","вместо","а","но","затем","потом",";"):
            return "alternative_or_clause"
        if i==start and word=="не":
            return "argument_negation"
        if word in (".","!","?") and i+1<end and seq[i][2]<seq[i+1][1]:
            return "sentence_boundary"
        if i>start and word in (",","и"):
            j = i+1
            if j<end and seq[j][0]=="не":
                return "coordinated_negation"
            if word=="," and j==end-1 and text[seq[j][1]:seq[j][2]].istitle():
                return "possible_vocative"
            while j<end and seq[j][0] in ("и","не","пожалуйста","сразу"):
                j += 1
            if j<end and (VERBS.get(seq[j][0],(None,None))[1]=="imperative"
                          or seq[j][0] in {"закрой","выключи","скажи","удали","покажи","отправь"}):
                return "coordinated_predicate"
    return None


def reduce_literal(text,seq):
    """Bind one contiguous free slot to a licensed head. Return atoms and their witnesses.

    NUL cannot occur in printable inputs or a lexical entry. It keeps an atom opaque to
    v3 token grouping, including its punctuation and any nested predicate or operator.
    """
    for h,(word,_,_) in enumerate(seq):
        domains,form = VERBS.get(word,((),None))
        if len(domains)==1 and SCHEMAS[domains[0]].literal:
            break
    else:
        return seq,{},[]
    op = domains[0]
    schema = SCHEMAS[op]
    depth = surface(seq)
    if depth is None:
        return [],{},["unbalanced_quote"]
    level = depth[h]
    # Leave an enclosing report and sentence punctuation for v3 constituents.
    end = next((i for i in range(h+1,len(seq)) if level and depth[i]==level
                and (i+1==len(seq) or depth[i+1]<level)),len(seq))
    if end>h+1 and seq[end-1][0] in (".","!","?") and (
            form=="infinitive" or seq[end-2][0] in v1.QUOTES.values() or level):
        end -= 1
    start = h+1
    # Keep comma-delimited courtesy outside the slot so it is still linked by v3.
    if start+3<=end and seq[start][0]==seq[start+2][0]=="," and seq[start+1][0] in ROLES["courtesy"]:
        start += 3
    if end>=start+2 and seq[end-2][0]=="," and seq[end-1][0] in ROLES["courtesy"]:
        end -= 2
    for role in sorted(ROLES["beneficiary"],key=len,reverse=True):
        n = len(role.split())
        if v1.words(seq[start:start+n])==role:
            start += n
            break
    chunks = [(h,h+1,"head",word)]
    markers = []
    for i in range(start,end):
        if depth[i]!=level:
            continue
        for marker in schema.markers+schema.incompatible:
            j = i+len(marker.split())
            if j<=end and v1.words(seq[i:j])==marker:
                if marker in schema.incompatible:
                    return [],{},["other_destination"]
                markers.append((i,j))
    if len(markers)>1:
        return [],{},["multiple_destinations"]
    if markers:
        a,b = markers[0]
        if a==start:
            start = b
        elif b==end:
            end = a
        else:
            return [],{},["destination_scope"]
        chunks.append((a,b,"object",op))
    elif word not in schema.implicit_heads:
        return [],{},["missing_destination"]
    if start<end:
        if issue:=boundaries(text,seq,depth,start,end):
            return [],{},[issue]
        value = text[seq[start][1]:seq[end-1][2]]
        if value in (".","!","?",",") or not value.strip("".join(v1.QUOTES)+"".join(v1.QUOTES.values())+" "):
            return [],{},["empty_literal"]
        chunks.append((start,end,schema.slot,value))
    atoms = {}
    packed = list(seq)
    for i,j,kind,value in sorted(chunks,reverse=True):
        ref = span(seq[i:j])
        atoms[tuple(ref)] = Part(kind,value,ref)
        packed[i:j] = [("\0",ref[1],ref[2])]
    return packed,atoms,[]


def clauses(seq,atoms):
    heads = [i for i,t in enumerate(seq)
             if t[0] in VERBS or (t[0]=="\0" and atoms["text",t[1],t[2]].kind=="head")]
    start = 0
    for a,b in zip(heads,heads[1:]):
        cuts = [i for i in range(a+1,b) if seq[i][0] in {"и","а","но","или","либо"}]
        if not cuts:
            cuts = [i for i in range(a+1,b) if seq[i][0]==","]
        if len(cuts)==1:
            yield seq[start:cuts[0]]
            start = cuts[0]+1
    yield seq[start:]


def local(text,seq,single,atoms):
    parts,common = constituents(text,seq)
    parts = [atoms.get(tuple(p.ref),p) for p in parts]
    errors,unbound = [],[]
    def find(*kinds):
        return [i for i,p in enumerate(parts) if p.kind in kinds]
    heads,objects,values = find("head"),find("object"),find(*SLOTS)
    if len(heads)>1 or len(objects)>1 or len(values)>2:
        return [],["multiple_roles"],[]
    h = heads[0] if heads else None
    if h is None and (not single or not (objects or values)):
        return [],["fragment"],[span(seq)]
    if h is None:
        domains,form = (APP,TIMER),"nominal"
    else:
        domains,form = VERBS[parts[h].value]
    # A head gets one typed slot. Incompatible fillers cannot be paired speculatively.
    types = {parts[o].value for o in objects}
    types.update(SLOTS[parts[i].kind] for i in values)
    possible = types.intersection(domains) if types else set(domains)
    if len(types)>1 or len(possible)!=1:
        return [],["argument_type"],[]
    domain = next(iter(possible))
    schema = SCHEMAS[domain]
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
            hole = schema.question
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
                    object=schema.object,
                    arguments={kind:code} if kind else {},polarity="negative" if neg else "positive",
                    addressee="unknown" if weak and act=="mention" and not (report or other) else recipient,
                    question=hole if act=="clarify" else None,excluded=v in exclusions,evidence=evidence))
    if len(values)==2 and len({tuple(c["arguments"].items()) for c in options})!=2:
        errors.append("incompatible_values")
    return options,list(dict.fromkeys(errors)),unbound


def analyze(text):
    seq = v1.tokens(text)
    if not seq or len(seq)>128:
        return dict(v1.unknown("budget"),scopes=[],blockers=["budget"],unbound=[])
    seq,atoms,issues = reduce_literal(text,seq)
    if issues:
        return dict(v1.unknown(issues[0]),scopes=[],blockers=issues,unbound=[])
    groups = [part for sentence in regions(seq) for part in clauses(sentence,atoms)]
    if len(groups)>8 or sum(len(scan(g)) for g in groups)>48:
        return dict(v1.unknown("budget"),scopes=[],blockers=["budget"],unbound=[])
    blockers = ["multiple_scopes"] if len(groups)>1 else []
    scopes,options,residue = [],[],[]
    for i,group in enumerate(groups):
        scope = span(group)
        candidates,errors,unbound = local(text,group,len(groups)==1,atoms)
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
    if set(item) not in ({"text"},{"text","reply"}):
        raise ValueError("unexpected annotation")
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
