"""Two-domain language worker. Only data enters or leaves the sealed analysis."""
import json
from pathlib import Path
import re
import sys

SRC = Path(__file__).resolve().parents[1]/"src"
sys.path.insert(0,str(SRC))
from skynet.targets import ENTITIES
from skynet.temporal import duration, quantity, UNITS

APP,TIMER = "OPEN_APP","SET_TIMER"
# Valency is independent of speech act. A shared verb can introduce either object.
VERBS = {}
for domains,imperative,infinitive in [
    ((APP,), "открой открывай", "открыть открывать"),
    ((TIMER,), "поставь ставь задай заведи установи устанавливай засеки отсчитай",
     "поставить ставить задать завести установить засечь отсчитать"),
    ((APP,TIMER), "запусти запускай включи включай", "запустить запускать включить включать"),
]:
    for word in imperative.split():
        VERBS[word] = VERBS[word+"те"] = (domains,"imperative")
    for word in infinitive.split():
        VERBS[word] = (domains,"infinitive")

ALIASES = {}
for item in ENTITIES["APP"]:
    for name in [item["title"],*item["aliases"]]:
        ALIASES.setdefault(name.lower().replace("ё","е"),set()).add(item["code"])

TOKEN = re.compile(r"\w+|[^\s\w]")
QUOTES = {"«":"»","\"":"\"","“":"”","„":"“","'":"'"}


def tokens(text):
    return [(m[0].lower().replace("ё","е"),m.start(),m.end()) for m in TOKEN.finditer(text)]


def words(seq):
    return " ".join(x[0] for x in seq)


def span(seq,turn="text"):
    return [turn,seq[0][1],seq[-1][2]]


def trim(seq):
    while seq and seq[0][0]==",":
        seq = seq[1:]
    while seq and seq[-1][0]==",":
        seq = seq[:-1]
    return seq


def context(seq,text):
    """Peel only complete, anchored scope markers. Never discard arbitrary prefixes."""
    scope = {}
    if seq and seq[-1][0] in (".","!","?"):
        if seq[-1][0]=="?":
            scope["question_mark"] = span(seq[-1:])
        seq = seq[:-1]
    for n in (2,1):
        if (len(seq)>n and seq[n][0]==":" and seq[n-1][0] in {
                "цитата","пример","сказал","сказала","написал","написала","повтори","произнеси"}
                and (n==1 or seq[0][0] in ("он","она") or text[seq[0][1]].isupper())):
            scope["report"] = span(seq[:n+1])
            seq = seq[n+1:]
            break
    if len(seq)>=2 and QUOTES.get(seq[0][0])==seq[-1][0]:
        scope["quote"] = span(seq)
        seq = seq[1:-1]
        if seq and seq[-1][0] in (".","!","?"):
            seq = seq[:-1]
    if seq and seq[0][0] in ("скайнет","помощник"):
        scope["assistant"] = span(seq[:1])
        seq = trim(seq[1:])
    elif len(seq)>2 and seq[1][0]=="," and text[seq[0][1]].isupper() and seq[0][0].isalpha() and seq[0][0] not in (
            "пожалуйста","прошу","если","когда","таймер","не","завтра","потом") and seq[0][0] not in VERBS:
        scope["vocative"] = span(seq[:1])
        seq = seq[2:]
    if seq and seq[0][0]=="пожалуйста":
        scope["courtesy"] = span(seq[:1])
        seq = trim(seq[1:])
    if seq and seq[-1][0]=="пожалуйста":
        scope["courtesy_end"] = span(seq[-1:])
        seq = trim(seq[:-1])
    return seq,scope


def alternatives(body):
    """Keep both sides and distinguish an excluded value from a negated predicate."""
    split = [j for j,t in enumerate(body) if t[0] in ("или","либо","а")]
    if not split:
        return [(body,False)],{}
    if len(split)!=1:
        return [],{}
    i = split[0]
    left,right = trim(body[:i]),trim(body[i+1:])
    if not left or not right:
        return [],{}
    a,b = left[0][0]=="не",right[0][0]=="не"
    if (body[i][0]=="а" and a==b) or (body[i][0]!="а" and (a or b)):
        return [],{}
    evidence = {"contrast":span(body[i:i+1])}
    if a or b:
        evidence["exclusion"] = span(left if a else right)
    return [(left[int(a):],a),(right[int(b):],b)],evidence


def slots(domain,body,head,ev):
    """Each candidate must consume a complete typed argument or expose a single hole."""
    implicit_timer = head.startswith(("засе","отсчит"))
    if domain==TIMER and body and body[0][0]=="на":
        ev["preposition"] = span(body[:1])
        body = body[1:]
        if not body:
            return []
    if not body:
        if domain==TIMER and "object" not in ev and not implicit_timer and VERBS[head][0]==(TIMER,):
            return []
        return [({},"ask_target" if domain==APP else "ask_duration")]
    raw = words(body)
    if domain==APP:
        ev.setdefault("object",span(body))
        ev["app"] = span(body)
        return [({"app":code},None) for code in sorted(ALIASES.get(raw,()))]
    if "object" not in ev and not implicit_timer:
        return []
    seconds = duration(raw)
    if seconds:
        ev["seconds"] = span(body)
        return [({"seconds":seconds},None)]
    n = quantity(raw)
    if n and 1<=n<=86400:
        ev["number"] = span(body)
        return [({"number":n},"ask_unit")]
    return []


def unknown(reason,options=None):
    return dict(act="unknown",reason=reason,selected=None,candidates=options or [])


def analyze(text,rank):
    seq,scope = context(tokens(text),text)
    report = bool({"quote","report"} & scope.keys())
    heads = [j for j,t in enumerate(seq) if t[0] in VERBS]
    weak = words(seq[:2])=="мне бы" and not heads
    if weak:
        if len(seq)==2:
            return unknown("no_object")
        domains,form = (APP,TIMER),"implicit"
        head,body,neg = seq[:2],seq[2:],[]
    elif not heads and words(seq[:1]) in ("таймер","отсчет") and words(seq[1:2])=="на":
        head,body,neg = seq[:1],seq[1:],[]
        domains = (TIMER,)
        scope["object"] = span(head)
    elif len(heads)==1:
        i = heads[0]
        head = seq[i:i+1]
        domains,form = VERBS[head[0][0]]
        prefix,body = seq[:i],seq[i+1:]
        neg = prefix[-1:] if prefix and prefix[-1][0]=="не" else []
        if neg:
            prefix = prefix[:-1]
        if form=="infinitive" and words(prefix) in ("можешь","можете","прошу","можно"):
            scope["modal"] = span(prefix)
        elif prefix and form=="imperative" and (not body or words(prefix)=="таймер"):
            if body:
                scope["object"] = span(prefix)
                domains = tuple(k for k in domains if k==TIMER)
            else:
                body = prefix
        elif prefix or (form=="infinitive" and not report):
            return unknown("unsupported_context")
    else:
        return unknown("multiple_predicates" if heads else "no_predicate")
    if "question_mark" in scope and not (report or weak or "modal" in scope):
        return unknown("question_scope")
    address = ("assistant" if "assistant" in scope else "other" if "vocative" in scope
               else "unknown" if report else "assistant")
    mention = report or address=="other"
    base = dict(scope,operation=span(head),polarity=span(neg or head),
                addressee=scope.get("assistant") or scope.get("vocative") or
                scope.get("quote") or scope.get("report") or scope.get("modal") or span(head))
    if body and body[0][0] in ("таймер","отсчет","программу","приложение"):
        if "object" in base:
            return unknown("duplicate_object")
        required = TIMER if body[0][0] in ("таймер","отсчет") else APP
        domains = tuple(k for k in domains if k==required)
        base["object"] = span(body[:1])
        body = body[1:]
    choices,links = alternatives(body)
    options = []
    for part,excluded in choices:
        before = len(options)
        if links and not part:
            return unknown("empty_alternative")
        for domain in domains:
            ev = dict(base,**links)
            for args,hole in slots(domain,part,words(head),ev):
                if (weak or links or neg) and hole:
                    continue
                ev.setdefault("object",span(head))
                act = ("mention" if mention else "negate" if neg else
                       "clarify" if hole else "request")
                ev["act"] = (ev.get("report") or ev.get("quote") or ev.get("vocative")
                             or (span(neg) if neg else ev.get("modal",span(head))))
                if act=="clarify":
                    ev["question"] = ev.get("number",ev["object"])
                options.append(dict(act=act,operation=domain,object="application" if domain==APP else "timer",
                    arguments=args,polarity="negative" if neg else "positive",addressee=address,
                    question=hole if act=="clarify" else None,excluded=excluded,evidence=ev))
        if before==len(options):
            return unknown("unbound_material",options)
    live = [i for i,c in enumerate(options) if not c["excluded"]]
    if len(live)!=1:
        return unknown("conflict" if live else "unresolved",options)
    index = live[0]
    best = options[index]
    if links and (len(options)!=2 or neg or options[0]["operation"]!=options[1]["operation"]
                  or options[0]["arguments"]==options[1]["arguments"]):
        return unknown("ambiguous_scope",options)
    if weak and not mention:
        # The same desire may be a statement. Only a clear class preference breaks this tie.
        options.append(dict(best,act="mention",addressee="unknown",
                            evidence=dict(best["evidence"],addressee=span(head))))
        if not (len(rank)>=2 and rank[0][0]==best["operation"] and rank[0][1]>=.48
                and rank[0][1]-rank[1][1]>=.20):
            return unknown("implicit_tie",options)
    return dict(act=best["act"],reason="implicit_prior" if weak and not mention else "typed",
                selected=index,candidates=options)


def fill(frame,reply):
    """One local reply. Never interpret a reply as a new directive."""
    hole = frame["question"]
    raw = tokens(reply)
    key = words(raw)
    if hole=="ask_target":
        codes = ALIASES.get(key,set())
        if len(codes)==1:
            return dict(app=next(iter(codes)),evidence={"app":[span(raw,"reply")]})
    elif hole=="ask_duration":
        seconds = duration(key.removeprefix("на "))
        if seconds:
            return dict(seconds=seconds,evidence={"seconds":[span(raw,"reply")]})
    elif hole=="ask_unit" and key in UNITS:
        seconds = frame["arguments"]["number"]*UNITS[key]
        if seconds<=86400:
            return dict(seconds=seconds,evidence={"seconds":[frame["evidence"]["number"],span(raw,"reply")]})
    return None


def read(item,model):
    text = item["text"]
    rank = model.rank(text)[:3] if model else []
    result = analyze(text,rank)
    result["rank"] = [[k,round(v,7)] for k,v in rank]
    if "reply" in item:
        result["answer"] = (fill(result["candidates"][result["selected"]],item["reply"])
                            if result["act"]=="clarify" else None)
    return result


def seal(event,args):
    # Core 0.55 language-only boundary, installed before reading the first input byte.
    if event=="open" or event.startswith(("os.","socket.","subprocess.","ctypes.","winreg.",
                                         "shutil.","glob.","pathlib.","import")):
        raise PermissionError("sealed language worker")


if __name__=="__main__":
    model = None
    if sys.argv[1]=="on":
        from skynet.classifier import Classifier
        from hashlib import sha256
        data = Path(sys.argv[2]).read_bytes()
        pin = json.loads((SRC/"skynet/resources.json").read_bytes())["nlu"]["sha256"]
        if sha256(data).hexdigest()!=pin:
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
    sys.addaudithook(seal)
    payload = json.loads(sys.stdin.buffer.read())
    output = [read(item,model) for item in payload]
    sys.stdout.buffer.write(json.dumps(output,ensure_ascii=False).encode())
