"""Independent head sources, typed relation assembly and two interchangeable rankers."""
from dataclasses import dataclass
from .learning import learned_heads, learned_edge
from .observation import Claim, Frame, OPEN, CLOSE, SET, STOP, groups, scan

RULES = {OPEN:{"открой","открывай","включи","запусти","запускай"},
         CLOSE:{"закрой","закрывай","заверши","выключи"},
         SET:{"поставь","установи","ставь","устанавливай","запусти","запускай"},
         STOP:{"отмени","останови","сбрось"}}


def rule_heads(atoms, normalize=False):
    for i,a in enumerate(atoms):
        if a.kind == "word":
            for skill,verbs in RULES.items():
                word = a.word.removesuffix("те") if normalize else a.word
                if word in verbs:
                    yield i,skill,1


def rule_edge(atoms, i):
    left = [a.kind for a in atoms[:i] if a.kind not in ("prep","punct","noun","courtesy")]
    return -1 if left[-1:] == ["neg"] else 1


def bindings(atoms, args, i, skill):
    clock = any(a.kind=="timer" for a in atoms)
    kinds = {g[0] for g in args.values()}
    if skill in (OPEN,CLOSE):
        if clock or kinds - {"app"}:
            return
    elif skill == STOP:
        if not clock or args:
            return
    elif "app" in kinds or not (args or clock):
        return
    neg = any(a.kind == "neg" for a in atoms)
    act = "deny" if neg and len(args) < 2 else "request"
    if not args:
        missing = "app" if skill in (OPEN,CLOSE) else "duration" if skill == SET else ""
        yield Claim(Frame(act, skill, hole=missing),i)
    elif len(args) == 1:
        focus, = args
        kind, values, _ = args[focus]
        hole = "app" if len(values)>1 else "unit" if kind=="number" else ""
        yield Claim(Frame(act,skill,values[0] if len(values)==1 else None,hole=hole),i,focus)
    elif len(args)==2:
        first,last = args
        for focus,other in ((first,last),(last,first)):
            if len(args[focus][1]) != 1 or len(args[other][1]) != 1 or "number" in kinds:
                continue
            x,y = args[focus][1][0],args[other][1][0]
            if x == y:
                yield Claim(Frame("conflict"))
                return
            yield Claim(Frame(act,skill,x,y),i,focus,other)


@dataclass(frozen=True)
class Option:
    claim: Claim
    sources: tuple
    score: int


def propose(obs, source, ranker, model, *, normalize=False):
    if source not in ("rules","learned","union") or ranker not in ("rules","learned"):
        raise ValueError("configuration")
    def stop(act):
        return [Option(Claim(Frame(act)),("context",),0)]

    if obs.mode != "command":
        return stop("dictation" if obs.mode=="dictation" else "unsupported")
    try:
        atoms = scan(obs.text,obs.catalog)
        if any(scan(t,obs.catalog) != atoms for t in obs.variants):
            return stop("conflict")
        for kind in ("quote","question","condition","compound"):
            if any(a.kind==kind for a in atoms):
                return stop(kind)
        args = groups(atoms)
    except ValueError:
        return stop("unsupported")
    consumed = {j for i,(_,_,end) in args.items() for j in range(i,end)}
    if any(a.kind=="join" and j not in consumed for j,a in enumerate(atoms)):
        return stop("compound")
    heads = {}
    if source in ("rules","union") or ranker=="rules":
        heads["rules"] = {(i,s):v for i,s,v in rule_heads(atoms,normalize)}
    if source in ("learned","union") or ranker=="learned":
        heads["learned"] = {(i,s):v for i,s,v in learned_heads(model,atoms,args)}
    proposals = {}
    for provider,table in heads.items():
        if provider != source and source != "union":
            continue
        if provider == "rules" and any(a.kind=="word" and not any(k==j for k,_ in table)
                                       for j,a in enumerate(atoms)):
            continue
        for i,s in table:
            for c in bindings(atoms,args,i,s):
                proposals.setdefault(c,[]).append(provider)
                if len(proposals)>8:
                    return stop("unsupported")
    if not proposals:
        return stop("unsupported")
    options = []
    for c,providers in proposals.items():
        value = heads[ranker].get((c.head,c.frame.skill),0)
        if c.except_at >= 0:
            edge = rule_edge if ranker=="rules" else lambda a,j: learned_edge(model,a,j)
            value += edge(atoms,c.focus) - edge(atoms,c.except_at)
        options.append(Option(c,tuple(providers),value))
    return sorted(options,key=lambda o:(-o.score,o.claim.head,o.claim.focus,o.claim.frame.skill))
