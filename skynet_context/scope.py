"""Partition around a command. No untyped token deletion, no guessed object IDs."""
from dataclasses import replace
from skynet_nlu.surface import FORMS, lex, boundary, CLOSE, STOP, OPEN, SET
from skynet_nlu.policy import verify, Decision
from .relations import Link, relation, SOFT, ADDRESS

SEPARATORS = {",","—","–",":","."}
FORBIDDEN = {"нет","отбой","нельзя","завтра","затем","потом","отложи","либо","или","бы",
             "подожди","стоп","запрещено","никогда","позже","через","послезавтра","только"}
OBLIQUE = {"хрома":"хром","блокнота":"блокнот","проводника":"проводник","калькулятора":"калькулятор",
           "дискорда":"дискорд","пейнта":"пейнт","эджа":"эдж","калька":"кальк"}


def boundary_evidence(tokens,start,end,kind):
    # A missing comma can be recovered only at an explicit imperative or at
    # a right-hand clause with a separately expressed subject or motive.
    if (not start or tokens[start-1].word in SEPARATORS) and (
            end==len(tokens) or tokens[end].word in SEPARATORS):
        return True
    if not start and end<len(tokens):
        return tokens[end].word in FORMS and not FORMS[tokens[end].word][1]
    if start and end==len(tokens):
        return (kind in ("intent","redundant") or
                kind=="fact" and end-start>=2 and tokens[start].kind=="word")
    return False


def splits(tokens):
    """A fact or motive must be attached at a clause edge. Permit local adjuncts too."""
    edges = [i for i,t in enumerate(tokens) if t.word in SEPARATORS]
    spans = []
    left = 0
    for right in edges+[len(tokens)]:
        if left<right:
            kind = relation(tokens[left:right])
            if kind:
                spans.append(Link(left,right,kind))
        left = right+1
    for i,t in enumerate(tokens):
        if t.word in FORMS and i:
            k = relation(tokens[:i])
            if k in {"intent","state","horizon","fact"} and boundary_evidence(tokens,0,i,k):
                spans.append(Link(0,i,k))
        if i and i+1<len(tokens) and i>=len(tokens)-12:
            k = relation(tokens[i:])
            if k in {"intent","redundant","fact"} and boundary_evidence(tokens,i,len(tokens),k):
                spans.append(Link(i,len(tokens),k))
        if t.word in {"для","на","у","прямо"}:
            for j in range(min(i+5,len(tokens)),i+1,-1):
                k = relation(tokens[i:j])
                if k in {"location","purpose"}:
                    spans.append(Link(i,j,k))
        if t.word in SOFT|ADDRESS and t.kind=="word":
            spans.append(Link(i,i+1,relation((t,))))
        if t.word=="вместо" and i+1<len(tokens):
            spans.append(Link(i,i+2,"substitute"))
    return sorted(set(spans))


def covers(tokens):
    """Enumerate maximal non-overlapping explanations. Stop on combinatorial ambiguity."""
    spans = splits(tokens)
    if len(spans)>14:
        raise ValueError("coverage_budget")
    found = {()}
    def visit(i,taken):
        if len(found)>5:
            raise ValueError("partition_budget")
        if i==len(spans):
            if all(any(s.start<r.end and r.start<s.end for r in taken) for s in spans):
                found.add(taken)
            return
        s = spans[i]
        if not taken or taken[-1].end<=s.start:
            visit(i+1,taken+(s,))
        if any(s.start<r.end and r.start<s.end for r in spans if r!=s):
            visit(i+1,taken)
    visit(0,())
    return sorted(found)


def project(x,links):
    """Check all submitted links anew against the source, then retain a source index map."""
    tokens = lex(x.text,x.catalog)
    if boundary(x,tokens):
        raise ValueError("boundary")
    if not links:
        return x,tuple(range(len(tokens)))
    if any(t.word in FORBIDDEN for t in tokens) or len(links)>8:
        raise ValueError("scope")
    used = set()
    substitute = None
    for s in links:
        if not 0<=s.start<s.end<=len(tokens) or used.intersection(range(s.start,s.end)):
            raise ValueError("overlap")
        a,b = s.start,s.end
        chunk = tokens[a:b]
        if s.role=="substitute":
            if substitute or b-a!=2 or chunk[0].word!="вместо":
                raise ValueError("contrast")
            term = OBLIQUE.get(chunk[1].word,chunk[1].word)
            if not any(term==name for name,uid in x.catalog):
                raise ValueError("target")
            substitute = (a,b,term)
        elif not s.role or relation(chunk)!=s.role:
            raise ValueError("unsupported_link")
        elif s.role in ("fact","intent","state","horizon","redundant"):
            if not boundary_evidence(tokens,a,b,s.role):
                raise ValueError("clause")
        elif s.role=="purpose":
            if any(t.word in OBLIQUE for t in chunk):
                raise ValueError("other_app")
        elif s.role not in ("discourse","address","location"):
            raise ValueError("role")
        if any(t.word in FORMS or t.kind in ("timer","contrast","prompt","noun","object_of")
               or t.word=="прошу" for t in chunk):
            raise ValueError("action")
        used.update(range(a,b))
    live = [i for i in range(len(tokens)) if i not in used]
    # Background facts cannot interrupt the action clause or act as its head.
    for s in links:
        if s.role not in ("intent","state","horizon","fact","redundant"):
            continue
        if any(i<s.start and tokens[i].word not in SEPARATORS for i in live) and any(
                i>=s.end and tokens[i].word not in SEPARATORS for i in live):
            raise ValueError("interruption")
    while live and tokens[live[0]].word in SEPARATORS:
        live.pop(0)
    while live and tokens[live[-1]].word in SEPARATORS:
        live.pop()
    if not live:
        raise ValueError("no_command")
    if substitute:
        a,b,term = substitute
        if a<live[-1] or sum(tokens[i].kind=="app" for i in live)!=1:
            raise ValueError("contrast_position")
    for i,j in zip(live,live[1:]):
        if j>i+1 and tokens[i].kind in ("number","unit","fixed","neg","contrast","prep"):
            raise ValueError("broken_argument")
    # Keep the original text at each surviving position, including punctuation.
    words = [x.text[tokens[i].start:tokens[i].end] for i in live]
    if substitute:
        words.extend(["а","не",term])
        live.extend([a,a,b-1])
    text = ""
    for word in words:
        text += (" " if text and word!="-ка" else "")+word
    y = replace(x,text=text,variants=())
    derived = lex(text,x.catalog)
    if len(derived)!=len(live):
        raise ValueError("merged")
    for t,i in zip(derived,live):
        if i not in used and (t.word,t.kind,t.values)!=(tokens[i].word,tokens[i].kind,tokens[i].values):
            raise ValueError("changed")
    return y,tuple(live)


def certify(x,links,proof):
    try:
        y,index = project(x,links)
        f = proof.frame
        if links and f.skill not in (OPEN,CLOSE,SET,STOP):
            return Decision("outside_scope")
        if any(s.role=="redundant" for s in links) and f.skill not in (CLOSE,STOP):
            return Decision("polarity")
        if links and proof.head>=0:
            tokens = lex(y.text,y.catalog)
            if tokens[proof.head].kind=="timer" and any(
                    s.role in {"state","fact","horizon","intent"} for s in links):
                return Decision("implicit")
        return verify(y,proof)
    except (ValueError,TypeError,AttributeError,IndexError):
        return Decision("invalid_partition")
