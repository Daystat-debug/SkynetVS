"""No fallback, no grant. Check the original token locations of a proposed sum."""
from dataclasses import dataclass
from ..language import NUMBERS, UNITS
from .observation import SET, TOKEN
from .policy import Decision, deny, allows


@dataclass(frozen=True)
class SumProof:
    head: int
    leaves: tuple
    total: int


def inspect_sum(obs,proof):
    if (obs.mode!="command" or not obs.session or not obs.event or len(obs.text)>256
            or len(obs.variants)>5 or any(v!=obs.text for v in obs.variants)):
        return deny("context")
    if type(proof) is not SumProof or type(proof.total) is not int or type(proof.head) is not int:
        return deny("proof")
    words = [m[0].lower().replace("ё","е") for m in TOKEN.finditer(obs.text)]
    if not 0<=proof.head<len(words)<=32 or not allows(words[proof.head],SET):
        return deny("head")
    if type(proof.leaves) is not tuple or not 2<=len(proof.leaves)<=3:
        return deny("arity")
    used, scales, total = {proof.head}, set(), 0
    starts = set()
    for pair in proof.leaves:
        if type(pair) is not tuple or len(pair)!=2 or not all(type(k) is int for k in pair):
            return deny("pointer")
        i,j = pair
        if not (0<=i<j<len(words) and j==i+1) or used.intersection(pair):
            return deny("binding")
        w = words[i]
        n = int(w) if w.isascii() and w.isdigit() and len(w)<=5 and w[0]!="0" else NUMBERS.get(w)
        scale = UNITS.get(words[j])
        if not n or not scale or scale in scales:
            return deny("quantity")
        scales.add(scale)
        total += n*scale
        starts.add(i)
        used.update(pair)
    # No removal of unparsed tokens. Every link joins two adjacent measured terms.
    for i,w in enumerate(words):
        if i in used:
            continue
        if w=="таймер" and words.count(w)==1:
            continue
        if w=="на" and i+1==min(starts):
            continue
        if w=="и" and i-2 in starts and i+1 in starts:
            continue
        return deny("uncovered")
    if (words.count("таймер")!=1 or words.count("на")!=1 or
            words.count("и")!=len(starts)-1 or total!=proof.total or not 1<=total<=86400):
        return deny("incomplete")
    return Decision("propose","verified_sum",(SET,total))
