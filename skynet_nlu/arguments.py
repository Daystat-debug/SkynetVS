"""Candidate construction. Values carry half-open atom intervals, also for exclusions."""
from dataclasses import dataclass

from .surface import Frame, OPEN, CLOSE, SET, STOP


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str
    values: tuple

    def scalar(self):
        return self.values[0] if len(self.values)==1 else None


@dataclass(frozen=True)
class Proof:
    frame: Frame
    head: int = -1
    goal: Span | None = None
    avoid: Span | None = None


def numeral(seq):
    if not seq:
        return None
    values = [a.values[0] for a in seq]
    if len(seq)>1:
        if any(a.word.isdecimal() for a in seq):
            raise ValueError("mixed")
        for a,b in zip(values,values[1:]):
            if not (a>=100 and b<100 or 20<=a<100 and b<10):
                raise ValueError("order")
    return sum(values)


def parts(atoms):
    i = 0
    while i < len(atoms):
        a = atoms[i]
        if a.kind == "app":
            yield Span(i,i+1,"app",a.values)
        if a.kind not in {"number","unit","fixed"}:
            i += 1
            continue
        begin, total, used = i, 0, set()
        while i<len(atoms) and atoms[i].kind in {"number","unit","fixed"}:
            start = i
            while i<len(atoms) and atoms[i].kind=="number":
                i += 1
            count = numeral(atoms[start:i])
            if i<len(atoms) and atoms[i].kind=="fixed" and count is None:
                seconds = atoms[i].values[0]
                scale = 3600 if seconds>=900 else 60
            elif i<len(atoms) and atoms[i].kind=="unit":
                if count is None and atoms[i].word not in {"час","минуту","секунду"}:
                    raise ValueError("missing")
                scale = atoms[i].values[0]
                seconds = scale*(count or 1)
            elif not used and count and count<=86400:
                yield Span(begin,i,"number",(count,))
                break
            else:
                raise ValueError("fragment")
            if scale in used or total+seconds>86400:
                raise ValueError("range")
            total += seconds
            used.add(scale)
            i += 1
            if (i+1<len(atoms) and (atoms[i].kind=="join" or atoms[i].word==",")
                    and atoms[i+1].kind in {"number","unit","fixed"}):
                i += 1
        if total:
            yield Span(begin,i,"duration",(total,))


def alternatives(atoms, head, skill, args):
    timer = any(a.kind=="timer" for a in atoms)
    if skill in (OPEN,CLOSE) and (timer or any(s.kind!="app" for s in args)):
        return
    app = any(a.kind=="noun" for a in atoms) or any(s.kind=="app" for s in args)
    if skill in (SET,STOP) and (app or skill==STOP and args):
        return
    if len(args)>2:
        return
    for goal in args or [None]:
        avoid = next((s for s in args if s!=goal),None)
        value = goal.scalar() if goal else None
        hole = ""
        if value is None and skill in (OPEN,CLOSE):
            hole = "app"
        if skill==SET:
            hole = "duration" if goal is None else "unit" if goal.kind=="number" else ""
        for act in (["deny","request"] if any(a.kind=="neg" for a in atoms) else ["request"]):
            frame = Frame(act,skill,value,avoid.scalar() if avoid else None,hole)
            yield Proof(frame,head,goal,avoid)
