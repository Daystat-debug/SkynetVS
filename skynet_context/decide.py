"""Compete full discourse readings. Verify the winner at original positions."""
from dataclasses import dataclass, astuple, asdict, replace
from threading import Lock

from skynet_nlu.surface import Frame, lex, boundary
from skynet_nlu.arguments import Proof
from skynet_nlu.decode import analyze
from skynet_nlu.policy import Pending, Decision
from .scope import project, covers, certify, modifications


@dataclass(frozen=True)
class Reading:
    links: tuple
    origin: tuple
    proof: Proof
    score: int
    veto: str = ""


@dataclass(frozen=True)
class Plan:
    options: tuple
    decision: Decision


def refuse(reason):
    return Plan((Reading((),(),Proof(Frame("unsupported")),0),),Decision(reason))


def propose(x,method="rules",model=None,raw=None):
    try:
        tokens = lex(x.text,x.catalog)
        guard = boundary(x,tokens)
        if not guard:
            # Speech attributed to a source competes at utterance level, before
            # any subclause can license a request. The independent veto remains.
            for i,t in enumerate(tokens):
                if t.word in {":","—",","} and any(u.word.startswith(
                        ("сказ","произнес","написа","записан","напечатан","попросил","объяснил",
                         "цитат","фраз","текст","команд","предложени","услышал","прочитал"))
                        for u in tokens[:i]):
                    return Plan((Reading((),(),Proof(Frame("quote")),100),),Decision("attribution"))
        partitions = [()] if guard else covers(tokens)
    except ValueError as exc:
        return refuse(str(exc))
    readings = {}
    interpretations = set()
    for links in partitions:
        try:
            if links:
                y,index = project(x,links)
            else:
                y,index = x,tuple(range(len(tokens)))
        except ValueError:
            continue
        r = analyze(y,method,model,raw[0] if raw else None)
        if r.decision.reason=="budget":
            return refuse("budget")
        veto = r.decision.reason if r.decision.reason in ("tie","uncalibrated") else ""
        if method=="classifier" and (not raw or raw[1]<.35):
            veto = "confidence"
        for rank,c in enumerate(r.options):
            f = c.frame
            # A rooted reading with a full partition beats unexplained input.
            # Null alternatives and scope prohibitions remain visible.
            score = (10 if f.act=="unsupported" else 100)-rank
            if rank:
                score -= 100
            if not links:
                score += 1
            # A missing role cannot also carry an exclusion. The flat parse of
            # class + member is ill-typed, not an independent competing intent.
            impossible = bool(f.hole and c.avoid)
            if impossible:
                score -= 120
            if rank==0 and not impossible and f.act in ("request","deny"):
                interpretations.add(f)
            candidate = Reading(links,index,c,score,veto)
            # Same meaning, different evidence. Prefer an explicit, typed
            # argument relation over a raw reading that left it unbound.
            explicit = (f in readings and not readings[f].links and not rank
                        and not veto and any(s.role=="destination" for s in links))
            if explicit or f not in readings or readings[f].score<score:
                readings[f] = candidate
    if not readings or len(readings)>8:
        return refuse("budget")
    options = tuple(sorted(readings.values(),key=lambda v:-v.score))
    best = options[0]
    if len(interpretations)>1 or len(options)>1 and best.score==options[1].score:
        return Plan(options,Decision("incompatible"))
    d = Decision(best.veto) if best.veto else certify(x,best.links,best.proof)
    return Plan(options,d)


class Turn:
    def __init__(self,x,plan,key,now):
        self.x,self.plan,self.key,self.now = x,plan,key,now
        self.lock,self.used = Lock(),False

    def answer(self,reply,key,now):
        with self.lock:
            if self.used:
                return Decision("consumed")
            self.used = True
        best = self.plan.options[0]
        if (not self.plan.decision.question or best.veto or
                certify(self.x,best.links,best.proof)!=self.plan.decision):
            return Decision("no_question")
        y,_ = project(self.x,best.links)
        # Discourse preference can only introduce an answer for this exact slot.
        try:
            tokens = lex(reply.text,reply.catalog)
            if tokens[0].word in {"лучше","давай","пусть","именно"} and len(tokens)>1:
                i = 2 if tokens[0].word=="пусть" and tokens[1].word=="будет" and len(tokens)>2 else 1
                reply = replace(reply,text=reply.text[tokens[i].start:])
            if self.plan.decision.question=="duration" and not reply.variants:
                links = tuple(s for s in modifications(lex(reply.text,reply.catalog))
                              if s.role in ("measure","fraction","day","quarters","inversion"))
                if links:
                    reply,_ = project(reply,links)
        except ValueError:
            return Decision("invalid_answer")
        return Pending(y,best.proof,self.key,self.now).answer(reply,key,now)


def predict(x,reply,method="rules",model=None,raw=None):
    plan = propose(x,method,model,raw)
    d = plan.decision
    answer = None
    if d.question:
        k = x.event+"/q"
        answer = Turn(x,plan,k,0).answer(replace(x,text=reply,event=x.event+"/a",variants=()),k,1)
    return dict(first=asdict(plan),answer=asdict(answer) if answer else None,
                options=[list(astuple(o.proof.frame)) for o in plan.options],
                question=d.question,effect=list((answer or d).effect) or None)
