"""Proof checks over primary text. No import of a generator, weights or old parser."""
from dataclasses import dataclass
from .observation import Input, Claim, OPEN, CLOSE, SET, STOP, scan, groups

# Reviewed imperative senses at the capability boundary. They license no action alone.
SENSES = {
    "открой":(OPEN,), "запусти":(OPEN,SET), "включи":(OPEN,),
    "закрой":(CLOSE,), "заверши":(CLOSE,), "выключи":(CLOSE,),
    "поставь":(SET,), "установи":(SET,),
    "отмени":(STOP,), "останови":(STOP,), "сбрось":(STOP,)
}


@dataclass(frozen=True)
class Decision:
    status: str
    reason: str
    effect: tuple = ()
    choices: tuple = ()


def deny(reason):
    return Decision("deny",reason)


def allows(word, skill):
    root = word.removesuffix("те")
    return skill in SENSES.get(root,())


def verify(obs: Input, claim: Claim) -> Decision:
    """Check a single proposed binding without asking another parser to pick one."""
    if obs.mode != "command" or not obs.session or not obs.event:
        return deny("context")
    if len(obs.variants)>5 or any(t != obs.text for t in obs.variants):
        return deny("disagreement")
    if claim.frame.act != "request":
        return deny(claim.frame.act)
    f = claim.frame
    try:
        atoms = scan(obs.text,obs.catalog)
        args = groups(atoms)
    except ValueError as ex:
        return deny(str(ex))
    if type(claim.head) is not int or not 0 <= claim.head < len(atoms):
        return deny("head")
    h = atoms[claim.head]
    if h.kind != "word" or not allows(h.word,f.skill):
        return deny("unlicensed_sense")
    if any(type(x) is not int or x < -1 for x in (claim.focus, claim.except_at)):
        return deny("pointer")
    indices = [x for x in (claim.focus,claim.except_at) if x >= 0]
    if len(indices)!=len(args) or set(indices)!=set(args) or (args and claim.focus < 0):
        return deny("coverage")
    if any(x is not None and type(x) not in (int,str) for x in (f.target,f.exclude)):
        return deny("value_type")
    occupied = {claim.head}
    for start,(_,_,end) in args.items():
        occupied.update(range(start,end))
    kinds = [a.kind for a in atoms]
    clock = f.skill in (SET,STOP)
    if (kinds.count("timer")>int(clock) or kinds.count("noun")>int(not clock)
            or kinds.count("courtesy")>1):
        return deny("domain")
    for j,a in enumerate(atoms):
        if j in occupied or a.kind in ("punct","courtesy","neg","contrast","timer","noun"):
            continue
        if a.kind=="prep" and clock and j+1 in args:
            continue
        return deny("unexplained")
    if claim.except_at >= 0:
        if kinds.count("neg")!=1 or kinds.count("contrast")!=1:
            return deny("no_exclusion_proof")
        neg, pivot = kinds.index("neg"), kinds.index("contrast")
        # A contrast must separate the two arguments. Negation must attach
        # directly to the excluded span, never to the predicate.
        gap = kinds[neg+1:claim.except_at]
        if (not min(indices)<pivot<max(indices) or neg>=claim.except_at
                or gap not in ([],["prep"],["noun"]) or f.target==f.exclude):
            return deny("scope")
        if f.exclude is None or f.hole or args[claim.except_at][1]!=(f.exclude,):
            return deny("excluded_binding")
    elif f.exclude is not None or "neg" in kinds or "contrast" in kinds:
        return deny("negative_or_partial")
    if f.skill == STOP:
        if args or "timer" not in kinds or f.target is not None or f.hole:
            return deny("cancel_target")
    elif not args:
        hole = "duration" if clock else "app"
        if f.target is not None or f.hole != hole or (clock and "timer" not in kinds):
            return deny("missing")
        return Decision("ask",hole,choices=() if clock else tuple(sorted({v for _,v in obs.catalog})))
    else:
        if any((kind=="app")==clock for kind,_,_ in args.values()):
            return deny("role_type")
        kind, values, _ = args[claim.focus]
        if len(values)>1:
            if f.target is None and f.hole=="app" and not clock:
                return Decision("ask","app",choices=values)
            return deny("ambiguous")
        if values != (f.target,):
            return deny("unbound")
        if kind=="number":
            return Decision("ask","unit") if f.hole=="unit" and len(args)==1 else deny("unit")
        if f.hole or any(g[0]=="number" for g in args.values()):
            return deny("incomplete")
        if f.skill==SET and h.word.removesuffix("те")=="запусти" and "timer" not in kinds:
            return deny("missing_domain")
    return Decision("propose","verified",(f.skill,f.target))


@dataclass(frozen=True)
class Reply:
    text: str
    question: str
    session: str
    epoch: int
    catalog: tuple
    at: int
    mode: str = "command"


class Pending:
    """One local question bound to a single observation. No cross-turn learning."""
    def __init__(self, obs, claim, key, now):
        self.obs, self.claim = obs,claim
        self.ask = verify(obs,claim)
        if self.ask.status != "ask" or not key:
            raise ValueError("not a question")
        self.key, self.start, self.consumed = key,now,False

    def answer(self, reply):
        if self.consumed:
            return deny("consumed")
        self.consumed = True
        o = self.obs
        if (reply.question != self.key or reply.session!=o.session or reply.epoch!=o.epoch
                or reply.catalog!=o.catalog or not self.start<=reply.at<self.start+15 or reply.mode!="command"):
            return deny("stale")
        if verify(o,self.claim) != self.ask:
            return deny("revoked")
        try:
            atoms = scan(reply.text,o.catalog)
            if not atoms:
                return deny("empty")
            f = self.claim.frame
            if self.ask.reason=="app":
                if len(atoms)!=1 or atoms[0].kind!="app" or len(atoms[0].values)!=1:
                    return deny("answer_type")
                value, = atoms[0].values
                if value not in self.ask.choices:
                    return deny("foreign_id")
            elif self.ask.reason=="unit":
                if len(atoms)!=1 or atoms[0].kind!="unit":
                    return deny("answer_type")
                value = f.target * atoms[0].values[0]
                if not 0 < value <= 86400:
                    return deny("range")
            else:
                start = int(atoms[0].kind=="prep")
                args = groups(atoms)
                if len(args)!=1 or start not in args or args[start][0]!="duration" or args[start][2]!=len(atoms):
                    return deny("answer_type")
                value, = args[start][1]
            return Decision("propose","answered",(f.skill,value))
        except ValueError:
            return deny("invalid_reply")
