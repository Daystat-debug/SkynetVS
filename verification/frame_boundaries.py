"""Token-level attachment inside a free slot. Deliberately has no operation vocabulary."""
from dataclasses import dataclass

QUESTION = {"как","что","где","когда","зачем","почему","куда","откуда","сколько","чем","кто"}
MODIFIER = {"не","только","сейчас","сразу","быстро","сначала","пожалуйста","уже","снова","еще"}
SEQUENCE = {"потом","затем","далее","после","тогда"}
JOINS = {",","и","а","но","или","либо","вместо","—","–",";"}
CONDITION = (("при","условии"),("при","наличии"),("при","отсутствии"),("при","возможности"),
             ("в","случае"),("как","только"),("если",),("когда",),("пока",),("раз",))
PERSON = ("ешь","ишь","ете","ите")


@dataclass(frozen=True)
class Unit:
    word: str
    lo: int
    hi: int

    @property
    def ref(self):
        return ["text",self.lo,self.hi]


def link(role,source,anchor,basis):
    return dict(role=role,span=source.ref,anchor=anchor.ref,basis=basis)


def plain(word):
    if word.endswith(("ись","тесь")):
        return word[:-2]
    return word.removesuffix("ся")


def infinitive(word):
    # -ти overlaps the singular imperative. A bare -ть also occurs in ответь.
    return len(word)>3 and plain(word).endswith(("ать","ять","еть","ить","оть","уть","ыть","чь"))


def directive(word):
    # A possible form, never a sufficient test on a word in isolation.
    stem = plain(word)
    return len(stem)>=3 and stem.endswith(("й","и","ь","те","шь")) and not infinitive(word)


def units(seq,depth,start,end):
    """Treat each outer quotation, including all its nested material, as one unit."""
    i = start
    while i<end:
        w,a,b = seq[i]
        j = i+1
        while j<end and depth[j]>depth[i]:
            j += 1
        yield Unit(w if j==i+1 else "",a,seq[j-1][2])
        i = j


def condition_at(group,i):
    for pattern in CONDITION:
        part = group[i:i+len(pattern)]
        if tuple(t.word for t in part)==pattern:
            return Unit(" ".join(pattern),part[0].lo,part[-1].hi)


def conditional_scope(governor,tail):
    """Require evidence of a subordinate state. Courtesy can qualify the whole request."""
    clause = []
    for t in tail:
        if t.word in JOINS or t.word in {".","!","?"}:
            break
        clause.append(t.word)
    if not governor or not clause:
        return "unattached_condition"
    if any(w in ("ты","вы","тебе","вам") or plain(w).endswith(PERSON) for w in clause):
        return "second_person"
    # Availability and permission readings compete with the inner question.
    if set(clause) & {"время","времени","возможность","можно","сложно","трудно","удобно","нетрудно"}:
        return "ambiguous_modifier"
    if not (len(clause)==1 and clause[0].endswith("о") or any(
            plain(w).endswith(("ет","ит","ют","ут","ат","ят","ло","ла","ли")) for w in clause)):
        return "no_subordinate_predicate"
    return None


def inspect(text,group,head,trace):
    """Every exposed join needs a content attachment or it blocks the entire utterance."""
    first = group[0]
    governor = first if first.word in QUESTION else None
    infinitives = []
    internal = False

    def reject(role,unit,basis):
        trace.append(link(role,unit,head,basis))
        return "boundary_"+role

    for i,unit in enumerate(group):
        word = unit.word
        before = group[i-1] if i else None
        after = group[i+1] if i+1<len(group) else None
        if not word:
            trace.append(link("quote",unit,governor or head,"balanced"))
            continue
        if word in {".","!","?"} and after and unit.hi<after.lo:
            return reject("uncertain",unit,"sentence_break")
        if before and after:
            tight = before.hi==unit.lo and unit.hi==after.lo
            if word=="," and tight and before.word.isascii() and after.word.isascii():
                continue
            if (word in {"—","–"} and before.word.isascii() and after.word.isascii()
                    and before.word.isalpha() and after.word.isalpha()):
                continue
            if word=="-" and after.lo==unit.hi:
                continue
        if cond:=condition_at(group,i):
            # Initial question word licenses a complement. A second-person
            # qualification can govern the outer request even after a question.
            if i==0 and word=="когда" and after and (infinitive(after.word) or
                    len(group)>2 and conditional_scope(governor,group[1:]) is None):
                continue
            if not i or internal or before.word=="только" or cond.word!="если":
                return reject("condition",cond,"unattached_condition")
            if reason:=conditional_scope(governor,group[i+1:]):
                return reject("condition",cond,reason)
            internal = True
            trace.append(link("inner_condition",cond,governor,"question_complement"))
            continue
        if word in SEQUENCE:
            return reject("uncertain",unit,"sequence_scope")
        if word in MODIFIER:
            if word=="только" and condition_at(group,i+1):
                continue
            if governor:
                anchor = after if after and infinitive(after.word) else governor
                trace.append(link("inner_modifier",unit,anchor,"question_scope"))
            elif i==0 or not after or before.word==",":
                return reject("uncertain",unit,"modifier_scope")
        if word in JOINS or (word=="-" and before and before.hi<unit.lo):
            if not before or not after:
                return reject("uncertain",unit,"dangling_join")
            if word=="," and (condition_at(group,i+1) or after.word in JOINS):
                continue
            if word=="," and after.word=="только" and condition_at(group,i+2):
                continue
            j = i+1
            while j<len(group) and group[j].word in MODIFIER|SEQUENCE|{"ты","вы"}:
                j += 1
            if j==len(group):
                return reject("uncertain",unit,"missing_predicate")
            right = group[j]
            if word=="и" and not before.word and not after.word:
                trace.append(link("parallel",unit,before,"two_quotes"))
                continue
            if (word in {"и","или","либо"} and infinitives and infinitive(right.word) and not internal
                    and all(t.word=="не" for t in group[i+1:j])):
                trace.append(link("embedded",right,infinitives[0],"parallel_infinitives"))
                continue
            # Permit a narrow nominal alternative only inside a governed question.
            if (word in {"или","либо"} and infinitives and not internal and j==i+1
                    and before.lo>infinitives[-1].hi and not directive(right.word)
                    and right.word.isalpha() and j+1==len(group)):
                trace.append(link("parallel",unit,infinitives[-1],"argument_alternatives"))
                continue
            if j+1==len(group) and directive(right.word) and j==i+1:
                return reject("uncertain",unit,"possible_nominal_or_vocative")
            if (directive(right.word) or plain(right.word).endswith(PERSON)) and right.word.isalpha():
                return reject("independent",right,"join_and_person_or_mood")
            if (word=="и" and j==i+1 and text[before.lo:before.hi].istitle()
                    and text[right.lo:right.hi].istitle() and not governor):
                trace.append(link("parallel",unit,before,"parallel_titles"))
                continue
            if internal and word=="," and governor and not directive(right.word):
                trace.append(link("resume",unit,governor,"conditional_insertion"))
                internal = False
                continue
            return reject("uncertain",unit,"unlicensed_join")
        if governor and infinitive(word):
            if not infinitives:
                trace.append(link("embedded",unit,governor,"question_infinitive"))
            infinitives.append(unit)
        # Without punctuation even a likely imperative can be a cited example.
        if (i and not governor and plain(word).endswith(("йте","й","ите"))
                and after and word.isalpha() and not word.endswith(("ый","ий","ой"))):
            return reject("uncertain",unit,"unmarked_predicate")
    return None
