"""Partition around a command. No untyped token deletion, no guessed object IDs."""
from dataclasses import replace
from skynet_nlu.surface import FORMS, lex, boundary, CLOSE, STOP, OPEN, SET
from skynet_nlu.policy import verify, Decision, magnitude
from .relations import Link, relation, SOFT, ADDRESS
from .license import licensed

SEPARATORS = {",","—","–",":","."}
FORBIDDEN = {"нет","отбой","нельзя","завтра","затем","потом","отложи","либо","или","бы",
             "подожди","стоп","запрещено","никогда","позже","через","послезавтра","только",
             "передумал","передумала","погоди","погодите","отмена","погоди","ошибся","ошиблась"}
OBLIQUE = {"хрома":"хром","блокнота":"блокнот","проводника":"проводник","калькулятора":"калькулятор",
           "дискорда":"дискорд","пейнта":"пейнт","эджа":"эдж","калька":"кальк"}


def boundary_evidence(tokens,start,end,kind):
    # A missing comma can be recovered only at an explicit imperative or at
    # a right-hand clause with a separately expressed subject or motive.
    if (not start or tokens[start-1].word in SEPARATORS) and (
            end==len(tokens) or tokens[end].word in SEPARATORS):
        return True
    if not start and end<len(tokens):
        if tokens[end].kind in ("now","courtesy","timer","prompt"):
            # Boundary can precede a complete command with a fronted role.
            # The entire remainder must still be discharged by the core proof.
            return any(a.word in FORMS and not FORMS[a.word][1] for a in tokens[end+1:])
        if kind=="horizon" and tokens[end].kind=="prep":
            return True
        return (tokens[end].word in FORMS and not FORMS[tokens[end].word][1]
                or kind=="state" and tokens[end].kind=="app" and end+1<len(tokens)
                and tokens[end+1].word in FORMS)
    if start and end==len(tokens):
        return (kind in ("intent","redundant") or
                kind=="fact" and end-start>=2 and tokens[start].kind=="word")
    return False


def referent(seq):
    # Unique antecedent, nominative need, one within-utterance object.
    if len(seq)<2 or seq[-1].kind!="app" or len(seq[-1].values)!=1 or seq[-2].word!="нужен":
        return False
    pre = seq[:-2]
    if pre and pre[0].word=="мне":
        pre = pre[1:]
    return not pre or relation(pre)=="purpose"


SMALL_UNIT = {"минутку":"минуту","секундочку":"секунду","часок":"час",
              "минутки":"минуты","секундочки":"секунды","минуток":"минут","секундочек":"секунд"}


def modifications(seq):
    """Derived atomic quantities and licensed attributes with their original extent."""
    for i,a in enumerate(seq):
        if a.word in ("текущий","активный","этот","мой","последний","запущенный") and (
                i+1<len(seq) and seq[i+1].kind=="timer"):
            yield Link(i,i+1,"current")
        if i+2<len(seq) and [t.word for t in seq[i:i+3]]==["три","четверти","часа"]:
            yield Link(i,i+3,"quarters")
        if a.word=="же" and i and seq[i-1].word in ("сразу","сейчас","теперь"):
            yield Link(i,i+1,"emphasis")
        if (a.kind=="prep" and i+1<len(seq) and seq[i+1].kind=="timer"
                and sum(t.kind=="timer" for t in seq)==1):
            yield Link(i,i+1,"destination")
        if a.word in SMALL_UNIT:
            yield Link(i,i+1,"measure")
        if (a.kind=="app" and len(a.values)>1 and i+1<len(seq) and seq[i+1].kind=="app"
                and len(seq[i+1].values)==1 and seq[i+1].values[0] in a.values):
            yield Link(i,i+1,"category")
        if (a.kind=="contrast" and i and seq[i-1].word in SEPARATORS and
                relation(seq[:i-1]) in ("state","fact","setting")):
            end = i+2 if i+1<len(seq) and seq[i+1].word in ("ты","вы") else i+1
            yield Link(i,end,"topic")
        if a.word=="сутки":
            yield Link(i,i+1,"day")
        if a.kind=="number" and i+3<len(seq) and seq[i+1].word=="с" and (
                seq[i+2].word=="половиной" and seq[i+3].kind=="unit" and seq[i+3].values[0]>1):
            if not i or seq[i-1].kind!="number":
                yield Link(i,i+4,"fraction")
        if a.word in ("минут","часов","секунд") and i+2<len(seq) and seq[i+1].word=="на":
            j = i+2
            while j<len(seq) and seq[j].kind=="number":
                j += 1
            if j>i+2:
                yield Link(i,j,"inversion")


def splits(tokens):
    """A fact or motive must be attached at a clause edge. Permit local adjuncts too."""
    edges = [i for i,t in enumerate(tokens) if t.word in SEPARATORS]
    spans = list(modifications(tokens))
    left = 0
    for right in edges+[len(tokens)]:
        if left<right:
            if not left and right<len(tokens) and referent(tokens[:right]):
                spans.append(Link(0,right,"antecedent"))
            kind = relation(tokens[left:right])
            if kind:
                spans.append(Link(left,right,kind))
        left = right+1
    for i,t in enumerate(tokens):
        if i and t.kind in ("now","courtesy","timer","prompt"):
            k = relation(tokens[:i])
            if k in {"intent","state","horizon","fact","setting"} and boundary_evidence(tokens,0,i,k):
                spans.append(Link(0,i,k))
        if i and t.kind=="prep" and relation(tokens[:i])=="horizon":
            spans.append(Link(0,i,"horizon"))
        if i and t.kind=="app" and relation(tokens[:i])=="state" and boundary_evidence(tokens,0,i,"state"):
            spans.append(Link(0,i,"state"))
        if t.word in FORMS and i:
            k = relation(tokens[:i])
            if k in {"intent","state","horizon","fact","setting"} and boundary_evidence(tokens,0,i,k):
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
            n = 3 if [a.word for a in tokens[i+1:i+3]]==["редактора","кода"] else 2
            spans.append(Link(i,i+n,"substitute"))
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
    insertion = {}
    # Each rewrite is rooted at the source token replacing it.
    for s in links:
        if not 0<=s.start<s.end<=len(tokens) or used.intersection(range(s.start,s.end)):
            raise ValueError("overlap")
        a,b = s.start,s.end
        chunk = tokens[a:b]
        if s.role in ("current","day","fraction","inversion","measure","category","topic","quarters","destination","emphasis"):
            if s not in modifications(tokens):
                raise ValueError("unproven_measure")
            if s.role=="quarters":
                insertion[a] = ["45","минут"]
            elif s.role=="measure":
                insertion[a] = [SMALL_UNIT[chunk[0].word]]
            elif s.role=="day":
                insertion[a] = ["24","часа"]
            elif s.role=="fraction":
                delta = (2*magnitude(chunk[:1])+1)*chunk[-1].values[0]//2
                if delta>86400:
                    raise ValueError("range")
                insertion[a] = [str(delta),"секунд"]
            elif s.role=="inversion":
                insertion[a] = ["на",str(magnitude(chunk[2:])),chunk[0].word]
        elif s.role=="antecedent":
            if a or not referent(chunk) or b>=len(tokens) or tokens[b].word not in SEPARATORS:
                raise ValueError("reference")
            tail = [i for i in range(b,len(tokens)) if tokens[i].word=="его"]
            if len(tail)!=1 or sum(t.kind=="app" for t in tokens)!=1 or not any(
                    t.word in FORMS and OPEN in FORMS[t.word][0] for t in tokens[b:]):
                raise ValueError("pronoun")
            insertion[tail[0]] = [chunk[-1].word]
            used.add(tail[0])
        elif s.role=="substitute":
            if substitute or chunk[0].word!="вместо":
                raise ValueError("contrast")
            if [t.word for t in chunk[1:]]==["редактора","кода"]:
                term = "редактор кода"
            elif b-a==2:
                term = OBLIQUE.get(chunk[1].word,chunk[1].word)
            else:
                raise ValueError("contrast")
            if not any(term==name for name,uid in x.catalog):
                raise ValueError("target")
            substitute = (a,b,term)
        elif not s.role or relation(chunk)!=s.role:
            raise ValueError("unsupported_link")
        elif s.role in ("fact","intent","state","horizon","redundant","setting","activity"):
            if not boundary_evidence(tokens,a,b,s.role):
                raise ValueError("clause")
        elif s.role=="purpose":
            if any(t.word in OBLIQUE for t in chunk):
                raise ValueError("other_app")
        elif s.role not in ("discourse","address","location"):
            raise ValueError("role")
        if s.role!="topic" and any(t.word in FORMS or t.kind in ("timer","contrast","prompt","noun","object_of")
               or t.word=="прошу" for t in chunk):
            raise ValueError("action")
        used.update(range(a,b))
    live = [i for i in range(len(tokens)) if i not in used or i in insertion]
    # Background facts cannot interrupt the action clause or act as its head.
    for s in links:
        if s.role not in ("intent","state","horizon","fact","redundant","setting","activity"):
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
        if any(tokens[i].word in ("не","а") for i in live) or sum(tokens[i].kind=="app" for i in live)!=1:
            raise ValueError("contrast_position")
    for i,j in zip(live,live[1:]):
        if j>i+1 and not any(s.start==i+1 and s.role=="destination" for s in links) and i not in insertion and tokens[i].kind in ("number","unit","fixed","neg","contrast","prep"):
            raise ValueError("broken_argument")
    # Keep the original text at each surviving position, including punctuation.
    words,order = [],[]
    for i in live:
        part = insertion.get(i,[x.text[tokens[i].start:tokens[i].end]])
        words.extend(part)
        order.extend([i]*len(part))
    live = order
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
        if links and not licensed(lex(x.text,x.catalog),links):
            return Decision("context_veto")
        if links and f.skill not in (OPEN,CLOSE,SET,STOP):
            return Decision("outside_scope")
        if any(s.role=="destination" for s in links) and (f.skill!=SET or not proof.goal or f.hole):
            return Decision("missing_quantity")
        if any(s.role=="current" for s in links) and f.skill!=STOP:
            return Decision("not_cancellation")
        if any(s.role=="antecedent" for s in links) and f.skill!=OPEN:
            return Decision("unbound")
        if any(s.role=="redundant" for s in links) and f.skill not in (CLOSE,STOP):
            return Decision("polarity")
        if links and proof.head>=0:
            tokens = lex(y.text,y.catalog)
            if tokens[proof.head].kind=="timer" and any(
                    s.role in {"state","fact","horizon","intent","setting","activity"} for s in links):
                return Decision("implicit")
        return verify(y,proof)
    except (ValueError,TypeError,AttributeError,IndexError):
        return Decision("invalid_partition")
