"""Check a certificate at source positions. Never construct or rank alternative commands."""
from dataclasses import dataclass
from threading import Lock

from .surface import FORMS, JOINT, OPEN, CLOSE, STOP, SET, fixed, boundary, lex, VALUES, SCALES


@dataclass(frozen=True)
class Decision:
    reason: str
    question: str = ""
    effect: tuple = ()
    choices: tuple = ()


def magnitude(tokens):
    digits = [t.values[0] for t in tokens if t.kind=="number"]
    if len(digits)!=len(tokens) or not digits:
        raise ValueError("number")
    if len(digits)>1:
        if any(t.word not in VALUES for t in tokens):
            raise ValueError("numeral")
        limit = 1000
        for n in digits:
            if n>=limit:
                raise ValueError("place")
            limit = 100 if n>=100 else 10 if n>=20 else 1
    return sum(digits)


def seconds(tokens):
    """Split at units, independently of the generator's forward scan."""
    total, previous, taken = 0, 0, set()
    for pos,t in enumerate(tokens):
        if t.kind not in ("unit","fixed"):
            continue
        chunk = tokens[previous:pos]
        if previous and chunk and (chunk[0].kind=="join" or chunk[0].word==","):
            chunk = chunk[1:]
        if t.kind=="fixed":
            if chunk:
                raise ValueError("fraction")
            delta = t.values[0]
            key = 60 if delta in (30,90) else 3600
        else:
            key = SCALES[t.word]
            if not chunk and t.word not in ("час","минуту","секунду"):
                raise ValueError("missing")
            delta = (magnitude(chunk) if chunk else 1)*key
        if key in taken:
            raise ValueError("duplicate")
        taken.add(key)
        total += delta
        previous = pos+1
    if previous!=len(tokens) or not 1<=total<=86400:
        raise ValueError("range")
    return total


def bind(tokens, span, expected, kinds):
    if (span.kind not in kinds or not 0<=span.start<span.end<=len(tokens)
            or type(expected) not in (int,str,type(None))):
        raise ValueError("span")
    chunk = tokens[span.start:span.end]
    if span.kind=="app":
        if len(chunk)!=1 or chunk[0].kind!="app":
            raise ValueError("object")
        values = chunk[0].values
    elif span.kind=="duration":
        values = (seconds(chunk),)
    else:
        values = (magnitude(chunk),)
        if values[0]>86400:
            raise ValueError("number")
    if span.values!=values or expected!=(values[0] if len(values)==1 else None):
        raise ValueError("binding")
    return values


def inspect(x, proof):
    tokens = lex(x.text,x.catalog)
    stop = boundary(x,tokens)
    f = proof.frame
    if stop or not x.session or not x.event or type(x.epoch)!=int or x.epoch<1:
        return Decision(stop or "identity")
    if f.act!="request":
        return Decision("not_request")
    if f.skill not in (OPEN,CLOSE,SET,STOP):
        if (proof.head==-1 and not proof.goal and not proof.avoid
                and fixed([a.word for a in tokens])==f):
            return Decision("auxiliary",effect=(f.skill,None))
        return Decision("unknown")
    h = proof.head
    if type(h)!=int or not 0<=h<len(tokens):
        return Decision("position")
    nominal = tokens[h].kind=="timer" and h==0 and proof.goal and not proof.avoid
    if not nominal and tokens[h].word not in FORMS:
        return Decision("predicate")
    skills, infinitive = ((SET,),False) if nominal else FORMS[tokens[h].word]
    if f.skill not in skills:
        return Decision("valency")
    app = f.skill in (OPEN,CLOSE)
    spans, hole, choices = {}, "", ()
    for role,span,value in (("goal",proof.goal,f.target),("avoid",proof.avoid,f.exclude)):
        if not span:
            if value is not None:
                return Decision("missing_source")
            continue
        if f.skill==STOP:
            return Decision("unexpected")
        values = bind(tokens,span,value,("app",) if app else ("duration","number"))
        if len(values)>1 or span.kind=="number":
            if role!="goal" or proof.avoid:
                return Decision("ambiguity")
            hole = "app" if app else "unit"
            choices = values
        for i in range(span.start,span.end):
            if i==h or i in spans:
                return Decision("overlap")
            spans[i] = role if i==span.start else ""
    if not proof.goal and f.skill!=STOP:
        hole = "app" if app else "duration"
    if hole!=f.hole or proof.avoid and (hole or f.target==f.exclude):
        return Decision("inconsistent")
    # Account for every atom. Keep negation, contrast and predicate positions in scope.
    trace = []
    timers = int(bool(nominal))
    nouns = preps = asks = prompts = 0
    verb = tokens[h].word
    for i,a in enumerate(tokens):
        if i in spans:
            if spans[i]:
                trace.append(spans[i])
        elif i==h:
            trace.append("head")
        elif a.kind in ("neg","contrast"):
            trace.append(a.kind)
        elif a.kind=="timer" and not app:
            timers += 1
        elif a.kind=="object_of" and f.skill==CLOSE:
            if spans.get(i+1) not in ("goal","avoid") or not verb.startswith(("заверш","останов","прекрат")):
                return Decision("object_scope")
            nouns += 1
        elif a.kind=="noun" and app:
            nouns += 1
            if proof.goal and spans.get(i+1) not in ("goal","avoid"):
                return Decision("noun_scope")
        elif a.kind=="prep" and f.skill==SET and spans.get(i+1) in ("goal","avoid"):
            preps += 1
        elif a.kind=="particle" and i==h+1 and not infinitive and verb not in JOINT:
            continue
        elif a.kind=="prompt" and i<h:
            prompts += 1
        elif a.kind in ("courtesy","now"):
            if a.word=="прошу":
                if i>=h:
                    return Decision("speech_act")
                asks += 1
        elif a.kind!="punct":
            return Decision("residual")
    if (asks+prompts>1 or infinitive and not asks or timers>1 or nouns>1+bool(proof.avoid)
            or (verb in JOINT)!=bool(prompts)):
        return Decision("authority")
    if verb.startswith("отсчита") and (not proof.goal or hole):
        return Decision("authority")
    if app and not proof.goal and nouns!=1:
        return Decision("missing_object_type")
    if not app and not timers and not verb.startswith("отсчита"):
        if f.skill!=SET or not preps or tokens[h].word not in {
                "поставь","поставьте","поставить","установи","установите","установить"}:
            return Decision("missing_timer")
    if proof.avoid:
        if "neg" not in trace or trace[trace.index("neg")+1:][:1]!=["avoid"]:
            return Decision("scope")
        trace.remove("head")
        if trace not in (["goal","contrast","neg","avoid"],["neg","avoid","contrast","goal"]):
            return Decision("contrast")
    elif "neg" in trace or "contrast" in trace:
        return Decision("negation")
    if hole:
        return Decision("incomplete",hole,choices=choices)
    return Decision("proven",effect=(f.skill,f.target))


def verify(x, proof):
    try:
        return inspect(x,proof)
    except (ValueError,TypeError,AttributeError,IndexError,KeyError):
        return Decision("invalid")


class Pending:
    """One host-owned question, bound to the exact snapshot and local generation."""
    def __init__(self,x,proof,key,now):
        self.x, self.proof, self.key, self.now = x,proof,key,now
        self.lock, self.used = Lock(), False

    def answer(self, reply, key, now):
        with self.lock:
            if self.used:
                return Decision("consumed")
            self.used = True
        x, f = self.x, self.proof.frame
        d = verify(x,self.proof)
        if (not d.question or not key or key!=self.key or not 0<=now-self.now<15
                or (reply.session,reply.epoch,reply.catalog)!=(x.session,x.epoch,x.catalog)
                or not reply.event or reply.event==x.event or reply.mode!="command" or reply.variants):
            return Decision("stale")
        try:
            atoms = lex(reply.text,reply.catalog)
            words = [a for a in atoms if a.kind!="punct" and a.word!="пожалуйста"]
            if d.question=="app":
                if words and words[0].kind=="noun":
                    words.pop(0)
                if len(words)!=1 or words[0].kind!="app" or len(words[0].values)!=1:
                    return Decision("name")
                value, = words[0].values
                if d.choices and value not in d.choices:
                    return Decision("foreign")
            elif d.question=="unit" and len(words)==1 and words[0].kind=="unit":
                value = f.target*words[0].values[0]
            else:
                changed = False
                if d.question=="unit" and words and words[0].kind=="neg":
                    if len(words)<5 or words[1].word!="на":
                        return Decision("correction")
                    j = next(i for i,t in enumerate(words) if i>1 and t.word=="на")
                    if magnitude(words[2:j-1] if words[j-1].word=="а" else words[2:j])!=f.target:
                        return Decision("anchor")
                    changed, words = True, words[j:]
                if words and words[0].kind=="prep":
                    words.pop(0)
                value = seconds(words)
                if d.question=="unit" and not changed:
                    if words[-1].kind!="unit" or magnitude(words[:-1])!=f.target:
                        return Decision("replacement")
            if type(value)==int and not 1<=value<=86400:
                return Decision("range")
            return Decision("answered",effect=(f.skill,value))
        except (ValueError,IndexError,StopIteration):
            return Decision("invalid_reply")
