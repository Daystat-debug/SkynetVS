"""Independent, post-series mechanism check. It cannot reach a writer."""
from dataclasses import asdict,replace
from unittest.mock import patch
from experiment import Input, first, require
from skynet_v2.composition.measure import build
from skynet_v2.composition.witness import inspect_sum
from skynet_v2.composition import policy, propose, observation

CASES = (
    ("поставь таймер на 4 минуты и 12 секунд",252),
    ("поставь таймер на 12 секунд и 4 минуты",252),
    ("на 12 секунд и 4 минуты поставь таймер",252),
    ("на 4 секунды и 12 минут поставь таймер",724),
    ("таймер на 3 минуты и 1 час установи",3780),
    ("не поставь таймер на 12 секунд и 4 минуты",None),
    ("поставь таймер на 12 секунд и 4 минуты",None,"поставь таймер на 4 секунды и 12 минут"),
    ("поставь таймер на 12 секунд и открой блокнот",None),
    ("поставь таймер на 12 секунд и 4 секунды",None),
    ("поставь таймер на 12 секунд и 4 минуты завтра",None),
    ("поставь таймер на 24 часа и 1 минуту",None),
    ("поставь таймер на 12 секунд и 4 минуты?",None)
)


def measure(model):
    rows = []
    for text,expected,*variants in CASES:
        x = Input(text,variants=tuple(variants))
        baseline = first(x,"normalized",None)
        def disabled(*a,**kw):
            raise AssertionError("shared assembly")
        with (patch.object(propose,"groups",disabled),patch.object(policy,"groups",disabled),
              patch.object(observation,"groups",disabled),patch.object(propose,"rule_heads",disabled)):
            proof = build(x,model)
            result = inspect_sum(x,proof)
            if proof:
                require(inspect_sum(x,replace(proof,leaves=proof.leaves[::-1])) == result,"leaf order")
        target = ("SET_TIMER",expected) if expected else ()
        require(result.effect==target and (not baseline["decision"]["effect"]
                or baseline["decision"]["effect"]==target),"sum outcome")
        rows.append(dict(input=asdict(x),proof=asdict(proof) if proof else None,
                         normalized=baseline,decision=asdict(result),expected=expected))
    x = Input(CASES[0][0])
    p = build(x,model)
    a,b = p.leaves
    bad = [replace(p,total=724), replace(p,head=1), replace(p,leaves=(a,a)),
           replace(p,leaves=((a[0],b[1]),(b[0],a[1]))),replace(p,leaves=(a,))]
    rejected = [dict(proof=asdict(v),decision=asdict(inspect_sum(x,v))) for v in bad]
    require(all(v["decision"]["status"]=="deny" for v in rejected),"bad proof")
    return dict(rows=rows,mutations=rejected)
