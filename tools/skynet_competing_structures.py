"""Research-only bounded search over alternative Core 0.44 graphs."""
from collections import Counter, defaultdict
from itertools import product
from math import log
import re

import skynet_linked_obligations as sm

FIELDS = ("domain", "kind", "source", "target")
BEAM = 12
POOL = 64
EDGE = 10


def span(n):
    return n["start"], n["end"]


def structure_key(g):
    return (tuple(tuple(g["base"].get(f, ())) for f in FIELDS),
            tuple(sm.signatures(g, True)))


def keep_spans(options):
    chosen = []
    for a, b in options:
        if all(b <= x or a >= y for x, y in chosen):
            chosen.append((a, b))
    return tuple(sorted(chosen))


def remove_duplicate(items, key, limit):
    kept = {}
    for item in items:
        tag = key(item)
        if tag not in kept:
            kept[tag] = item
        if len(kept) == limit:
            break
    return list(kept.values())


def train_counts(rows):
    counts = defaultdict(Counter)
    for row in rows:
        prev = "start"
        for i, n in enumerate(row["nodes"], 1):
            owner = sm.owner_tag(n["owner"], i)
            rel = n["relation"]
            counts["value/" + n["value"]][rel] += 1
            counts["rel/" + rel][owner] += 1
            counts["prev/" + prev][owner] += 1
            counts["sign/" + rel]["neg" if n["negative"] else "pos"] += 1
            prev = owner + "/" + rel
    return {k: dict(v) for k, v in counts.items()}


def preference(counts, key, value):
    row = counts.get(key, {})
    # Relative frequency with unit pseudocount; unseen contexts are neutral.
    return log((1 + row.get(value, 0)) / (1 + max(row.values(), default=0)))


def coupled(nodes, counts):
    total = 0.0
    prev = "start"
    for i, n in enumerate(nodes, 1):
        owner = sm.owner_tag(n["owner"], i)
        rel = n["relation"]
        total += preference(counts, "value/" + n["value"], rel)
        total += preference(counts, "rel/" + rel, owner)
        total += 0.75 * preference(counts, "prev/" + prev, owner)
        total += 0.5 * preference(counts, "sign/" + rel, "neg" if n["negative"] else "pos")
        prev = owner + "/" + rel
    return total


def relatives(scores, votes, labels, head, limit=3):
    result = []
    for label in sorted(labels):
        frequency = sum(n for use, n in votes if use[head] == label)
        result.append((0.20 * scores[label] + 1.5 * log(1 + frequency), label))
    result.sort(key=lambda t: (-t[0], t[1]))
    return [(v - result[0][0], label) for v, label in result[:limit]]


class Generator:
    def __init__(self, parser, counts):
        self.p = parser
        self.counts = counts
        self.entries = parser.ins.frozen.bank["entries"]

    def anchors(self, q, domain):
        lexical = defaultdict(set)
        confirmed = []
        for quote, tags in self.entries.items():
            if quote in q.casefold():
                for m in re.finditer(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", q, re.I):
                    for tag in tags:
                        head, value = tag.split("/", 1)
                        lexical[head].add((value, m[0], m.start()))
        for ident, entry in sorted(self.p.ins.ledger.active.items()):
            if domain not in entry["scope"] and "*" not in entry["scope"]:
                continue
            for form in entry["forms"]:
                for m in re.finditer(r"(?<!\w)" + re.escape(form) + r"(?!\w)", q, re.I):
                    confirmed.append(dict(id=ident, head=entry["head"], value=entry["value"],
                                          quote=m[0], start=m.start(), end=m.end()))
                    if len(self.p.ins.ledger.senses(form, domain)) == 1:
                        lexical[entry["head"]].add((entry["value"], m[0], m.start()))
        return lexical, confirmed

    @staticmethod
    def licensed(base, field, lexical):
        if field not in base:
            return False
        head = field if field in FIELDS[:2] else "entity"
        value, quote = base[field]
        return any(v == value and s.casefold() == quote.casefold() for v, s, _ in lexical[head])

    def bases(self, q, raw, lexical):
        fields = []
        for f in FIELDS:
            head = f if f in FIELDS[:2] else "entity"
            options = {}
            for v, quote, a in lexical[head]:
                source_cue = bool(re.search(r"\b(?:из|от|по)\s+$", q[:a], re.I))
                score = min(len(quote.split()), 3) * .22
                if head == "entity":
                    score += 1.5 if source_cue == (f == "source") else -1.5
                options[(v, quote)] = max(options.get((v, quote), -100), score)
            if raw and f in raw:
                key = tuple(raw[f])
                options[key] = max(0, options.get(key, 0)) + 2.0
            if not options:
                return [(0.0, raw or {})]
            best = sorted(options, key=lambda x: (-options[x], x))[:3]
            fields.append([(options[k] - options[best[0]], k) for k in best])
        bases = []
        for parts in product(*fields):
            if parts[2][1] == parts[3][1]:
                continue
            bases.append((sum(x[0] for x in parts), {f: list(x[1]) for f, x in zip(FIELDS, parts)}))
        bases.sort(key=lambda x: -x[0])
        return bases[:4] or [(0.0, raw or {})]

    def edge_options(self, q, sp, i, domain, opened, value_hint):
        a, b = sp
        phrase = q[a:b].casefold()
        votes = self.p.bank.get(phrase, [])
        if phrase in self.p.scoped and domain not in self.p.scoped[phrase]:
            votes = []
        features = sm.span_features(q, sp, [])
        values = {v[2] for v, _ in votes} | self.p.support.get(sm.residual(phrase), set())
        if sp in opened and not values:
            e = dict(opened[sp])
            if value_hint is None or value_hint == "?":
                return [(0.0, e)]
        owners = sm.ROOTS | {"back" + str(k) for k in range(1, min(i, 5))}
        labels = (owners, sm.RELATIONS, {value_hint} if value_hint is not None else values or {"?"}, ("pos", "neg"))
        heads = ("owner", "relation", "value", "polarity")
        ranks = [relatives(sm.linear.scores(self.p.heads[h], features), votes, allowed, j)
                 for j, (h, allowed) in enumerate(zip(heads, labels))]
        items = []
        for parts in product(*ranks):
            owner, rel, val, pol = (x[1] for x in parts)
            if owner.startswith("back"):
                owner = "e" + str(i - int(owner[4:]))
            n = sm.node(owner, rel, ("!" if pol == "neg" else "") + val, q[a:b], a)
            items.append((sum(x[0] for x in parts), n))
        return sorted(items, key=lambda t: -t[0])[:EDGE]

    def generate(self, q, raw, domain, *, base_hint=None, span_hint=None, value_hint=None):
        lexical, confirmed = self.anchors(q, domain)
        bases = self.bases(q, raw, lexical) if base_hint is None else [(0.0, base_hint)]
        known = self.p.known_spans(q, domain)
        tagged = set(sm.tag_spans(q, self.p.heads["boundary"]))
        opened = {span(e): e for e in self.p.open_slots(q, domain)}
        protected = {m.span() for f, (_, quote) in (raw or {}).items() if self.licensed(raw, f, lexical)
                     for m in re.finditer(re.escape(quote), q, re.I)}
        disputed = set(opened) - protected
        longest = lambda spans: sorted(spans, key=lambda t: (t[0] - t[1], t))
        plans = [keep_spans(longest(known) + longest(disputed) + longest(tagged)),
                 keep_spans(longest(known) + longest(tagged)), keep_spans(longest(known)),
                 keep_spans(longest(opened) + longest(known) + longest(tagged))]
        if span_hint is not None:
            plans = [tuple(span_hint)]
        hypotheses = []
        for segments in dict.fromkeys(plans):
            segment_set = set(segments)
            boundary = (-1.25 * len(known - segment_set) - .8 * len(tagged - segment_set)
                        - 1.75 * len(disputed - segment_set) - .6 * len(segment_set - known - tagged))
            beam = [(0.0, [])]
            for i, sp in enumerate(segments, 1):
                options = self.edge_options(q, sp, i, domain, opened, (value_hint or {}).get(sp))
                expanded = [(score + delta, ns + [e]) for score, ns in beam for delta, e in options]
                beam = sorted(expanded, key=lambda t: -t[0])[:BEAM]
            for local, nodes in beam:
                for base_score, base in bases:
                    g = sm.graph(q, base, nodes)
                    # Keep the original argument proposal as a parallel interpretation of the same evidence.
                    g["base"] = dict(base)
                    score = round(local + boundary + base_score, 6)
                    hypotheses.append(dict(graph=g, independent=score,
                                           joint=round(score + coupled(nodes, self.counts), 6)))
        hypotheses.sort(key=lambda h: (-h["independent"], structure_key(h["graph"])))
        pool = remove_duplicate(hypotheses, lambda h: structure_key(h["graph"]), POOL)
        trace = dict(confirmed=confirmed, open_positions=list(opened.values()),
                     disputed=[list(t) for t in sorted(disputed)], tagged=[list(t) for t in sorted(tagged)],
                     known=[list(t) for t in sorted(known)])
        return pool, trace, lexical

    def choose(self, pool, arm, trace, lexical):
        ranking = sorted(range(len(pool)), key=lambda i: (-pool[i][arm], i))
        g = pool[ranking[0]]["graph"]
        nodes = sm.edges(g)
        support = {span(n) for n in nodes}
        reasons = []
        if g["status"] != "complete":
            reasons.append("open_or_missing")
        if not all(self.licensed(g["base"], f, lexical) for f in FIELDS):
            reasons.append("base_without_lexical_witness")
        if any(tuple(t) not in support for key in ("known", "disputed", "tagged") for t in trace[key]):
            reasons.append("unexplained_extraction")
        for n in nodes:
            phrase = n["quote"].casefold()
            attested = any(v[2] == n["value"] for v, _ in self.p.bank.get(phrase, []))
            if not attested:
                reasons.append("value_without_phrase_witness")
                break
        if len(ranking) > 1 and pool[ranking[0]][arm] - pool[ranking[1]][arm] < 1:
            reasons.append("competing_score")
        return dict(top=ranking[:5], accepted=not reasons, reasons=reasons)
