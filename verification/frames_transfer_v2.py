"""Transfer v2. Resolve a literal slot before applying the frozen composition rules."""
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import frames as v1
from frames import span
from frames_v2 import scan, Part, ROLES
from frames_v3 import regions, supported
from frames_transfer import clauses, local, surface
from frame_schemas import SCHEMAS, VERBS
from frame_boundaries import Unit, condition_at, inspect, link, units


def reduce_literal(text,seq,trace):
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
    head = Unit(*seq[h])
    if depth is None:
        pos = next((i for i in reversed(range(len(seq))) if seq[i][0] in v1.QUOTES),h)
        trace.append(link("uncertain",Unit("",seq[pos][1],seq[-1][2]),head,"unbalanced_quote"))
        return [],{},["unbalanced_quote"]
    level = depth[h]
    prefix = list(units(seq,depth,0,h))
    for k in range(len(prefix)):
        if cond:=condition_at(prefix,k):
            trace.append(link("condition",cond,head,"preposed"))
            return [],{},["boundary_condition"]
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
        if issue:=inspect(text,list(units(seq,depth,start,end)),head,trace):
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


def analyze(text):
    seq = v1.tokens(text)
    if not seq or len(seq)>128:
        return dict(v1.unknown("budget"),scopes=[],blockers=["budget"],unbound=[])
    trace = []
    seq,atoms,issues = reduce_literal(text,seq,trace)
    if issues:
        return dict(v1.unknown(issues[0]),scopes=[],blockers=issues,unbound=[],boundary=trace)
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
    if atoms:
        for c in options:
            if not SCHEMAS[c["operation"]].literal:
                continue
            ev = c["evidence"]
            for key in ("quote","report","courtesy","time","beneficiary","modal","polarity"):
                if key not in ev or key=="polarity" and c["polarity"]!="negative":
                    continue
                role = "report" if key in ("quote","report") else "outer_modifier"
                edge = dict(role=role,span=ev[key],anchor=ev["operation"],basis=key)
                if edge not in trace:
                    trace.append(edge)
        result["boundary"] = trace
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
