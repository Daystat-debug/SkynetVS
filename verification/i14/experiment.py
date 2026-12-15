"""Open I14 preparation only. Run after the experiment protocol is pinned."""
from math import sqrt
from statistics import mean, variance
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from stream import save
from courses import ARMS, DOMAINS, FAMILIES, SCENARIOS, SEED, course, totals
from panels import bridge, calibration
import russian
import expansion


def paired(rows, a, b):
    # A family is a single sequence, not an individual step, variant or world.
    def delta(c):
        def wins(arm):
            return sum(step["outcomes"][arm]["confirmed"] == c["rules"][t]
                       for t, step in enumerate(c["steps"], 9))
        return (wins(a)-wins(b))/4

    by_domain = [[delta(r) for r in rows if r["domain"] == k] for k in DOMAINS]
    effect = mean(map(mean, by_domain))
    se = sqrt(sum(variance(x)/len(x) for x in by_domain))/len(by_domain)
    return dict(effect=effect, se=se, interval=[effect-1.96*se, effect+1.96*se],
                domains=list(map(mean, by_domain)))


CONTRASTS = (("prior", "fixed_prior"), ("prior", "adaptive_zero"),
             ("learned", "learned_fixed"), ("learned", "adaptive_zero"),
             ("learned", "permuted"), ("learned", "irrelevant"),
             ("learned", "static"), ("learned", "unchecked"))


def run():
    catalog, rows, summaries, contrasts = {}, [], {}, {}
    for scenario in SCENARIOS:
        group = [course(domain, scenario, i, catalog)
                 for domain in DOMAINS for i in range(FAMILIES)]
        rows.extend(group)
        summaries[scenario] = {arm: totals(group, arm, catalog) for arm in ARMS}
        contrasts[scenario] = {a+"-"+b: paired(group, a, b) for a, b in CONTRASTS}
    cal, text, revision = calibration(), russian.run(bridge), expansion.run()
    return dict(version=1, seed=SEED, domains=DOMAINS, catalog=catalog, courses=rows,
                calibration=cal, russian=text, expansion=revision, comparisons=contrasts,
                summary=dict(families=len(rows), calibration=cal["summary"], russian=text["summary"],
                             expansion=revision["summary"], results=summaries))


if __name__ == "__main__":
    save(run())
