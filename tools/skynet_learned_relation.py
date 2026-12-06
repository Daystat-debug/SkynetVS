"""Core 0.38 lab. Supervised span typing and endpoint orientation on question text."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from random import Random
import re


FIELDS = ("domain", "kind", "source", "target")
TOKEN = re.compile(r"\w+|[^\w\s]")
EPOCHS = 12
SEED = 38


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    quote: str
    words: tuple


def spans(question, width):
    tokens = list(TOKEN.finditer(question))
    result = []
    for i, first in enumerate(tokens):
        words = []
        for j in range(i, min(i + width, len(tokens))):
            if not tokens[j][0][0].isalnum():
                break
            words.append(tokens[j][0].casefold())
            result.append(Span(i, j+1, question[first.start():tokens[j].end()], tuple(words)))
    return [t[0].casefold() for t in tokens], result


@lru_cache(maxsize=16384)
def lexical(words):
    features = {"len=" + str(len(words)), "phrase=" + " ".join(words)}
    for i, w in enumerate(words):
        key = str(i) + "="
        features.update((key+w, key+w[:4]+"/", key+"/"+w[-3:]))
        padded = "^"+w+"$"
        features.update(key+"~"+padded[j:j+3] for j in range(len(padded)-2))
    return tuple(sorted(features))


def role_features(words, span, kind):
    left = words[max(0, span.start-3):span.start][::-1]
    right = words[span.end:span.end+3]
    features = ["bias", "kind="+kind, "head="+span.words[0][:4]]
    for side, context in (("l",left), ("r",right)):
        features.extend(f"{side}{i}={w[:5]}" for i,w in enumerate(context))
    return tuple(features)


class Trainer:
    """Lazy integer sums give the time average of online multiclass perceptron weights."""
    def __init__(self):
        self.w = defaultdict(Counter)
        self.total = Counter()
        self.last = Counter()
        self.step = 0

    def observe(self, features, label):
        scores = Counter()
        for f in features:
            scores.update(self.w.get(f, {}))
        best = min((*scores, "O"), key=lambda k: (-scores[k], k))
        self.step += 1
        if best == label:
            return
        for f in features:
            self.change(f,label,1)
            self.change(f,best,-1)

    def change(self, feature, label, delta):
        key = feature,label
        self.total[key] += (self.step-self.last[key])*self.w[feature][label]
        self.last[key] = self.step
        self.w[feature][label] += delta

    def finish(self):
        weights = defaultdict(dict)
        for (f,k), last in sorted(self.last.items()):
            v = self.total[f,k] + (self.step + 1 - last)*self.w[f][k]
            if v:
                weights[f][k] = round(v/self.step, 6)
        return dict(weights)


def fit(samples):
    width = max(len(TOKEN.findall(quote)) for row in samples for _,quote in row["hint"].values())
    positive, negative, oriented = [], [], []
    for row in samples:
        hint = row["hint"]
        words, candidates = spans(row["q"], width)
        by_quote = {quote: (field,label) for field,(label,quote) in hint.items()}
        found = []
        for span in candidates:
            features = lexical(span.words)
            if span.quote not in by_quote:
                negative.append((features, "O"))
                continue
            field, label = by_quote[span.quote]
            found.append(field)
            head = field if field in ("domain","kind") else "entity"
            positive.append((features, head+"/"+label))
            if head == "entity":
                oriented.append((role_features(words,span,hint["kind"][0]),field))
        if sorted(found) != sorted(FIELDS):
            raise ValueError(f"unrecoverable training spans: {row['q']}")
    rng = Random(SEED)
    tags, roles = Trainer(), Trainer()
    for _ in range(EPOCHS):
        # Re-sample background spans each epoch. Both heads see only training questions.
        epoch = positive + rng.sample(negative, min(len(negative), 3*len(positive)))
        rng.shuffle(epoch)
        rng.shuffle(oriented)
        for features,label in epoch:
            tags.observe(features,label)
        for features,label in oriented:
            roles.observe(features,label)
    return dict(width=width, tags=tags.finish(), roles=roles.finish())


def scores(weights, features):
    total = Counter()
    for f in features:
        total.update(weights.get(f, {}))
    return total


def alternatives(options):
    """Collapse repeat mentions of one value before comparing competing meanings."""
    ordered = sorted(options, key=lambda x: -x[0])
    seen = set()
    for score,value,span in ordered:
        if value not in seen:
            seen.add(value)
            yield score,value,span


def interpret(question, model, margin):
    words, candidates = spans(question, model["width"])
    buckets = defaultdict(list)
    for span in candidates:
        values = scores(model["tags"], lexical(span.words))
        if not values:
            continue
        label = max(values, key=values.get)
        advantage = values[label] - values["O"]
        if label == "O" or advantage <= margin:
            continue
        head, value = label.split("/")
        buckets[head].append((advantage, value, span))
    result = {}
    for head in ("domain","kind"):
        top = list(alternatives(buckets[head]))
        if not top or len(top)>1 and top[0][0]-top[1][0] <= margin:
            return None
        _,value,span = top[0]
        result[head] = [value,span.quote]
    # Joint assignment on two disjoint mentions. Reversing the arguments is a competitor.
    entities = []
    for strength,label,span in buckets["entity"]:
        orientation = scores(model["roles"], role_features(words,span,result["kind"][0]))
        entities.append((strength,label,span,orientation["source"]-orientation["target"]))
    choices = {}
    for a,b in product(entities, repeat=2):
        av,src,left,ls = a
        bv,dst,right,rs = b
        if left.end > right.start and right.end > left.start or src == dst == "unknown":
            continue
        score = av+bv+ls-rs
        pair = src,dst
        if pair not in choices or score > choices[pair][0]:
            choices[pair] = score,left.quote,right.quote
    ranked = sorted(choices, key=lambda k:-choices[k][0])
    if not ranked or len(ranked)>1 and choices[ranked[0]][0]-choices[ranked[1]][0] <= margin:
        return None
    src,dst = ranked[0]
    _,left,right = choices[src,dst]
    return {**result,"source":[src,left],"target":[dst,right]}
