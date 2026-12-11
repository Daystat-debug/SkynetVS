"""Small transparent structured perceptrons. Plain JSON weights only."""
from collections import Counter
from dataclasses import replace
from .semantics import Frame

LABELS = ["O"] + [p + role for role in ("predicate", "negation", "target", "exclude") for p in ("B-", "I-")]


def tags(size, spans):
    result = ["O"] * size
    for role, begin, end, *_ in spans:
        result[begin:end] = ["B-" + role] + ["I-" + role] * (end - begin - 1)
    return result


def feats(words, i, prev, label):
    word = words[i]
    prefix = label + ":"
    return [prefix + k for k in ("bias", "p=" + prev, "w=" + word, "head=" + word[:3],
            "tail=" + word[-2:], "l=" + (words[i-1] if i else "^"),
            "r=" + (words[i+1] if i+1 < len(words) else "$"), "digit=" + str(word.isdecimal()))]


def decode(words, weights):
    paths = {"^": (0, [])}
    for i in range(len(words)):
        next_paths = {}
        for label in LABELS:
            options = []
            for prev, (score, seq) in paths.items():
                if label.startswith("I-") and prev[2:] != label[2:]:
                    continue
                value = score + sum(weights.get(k, 0) for k in feats(words, i, prev, label))
                options.append((value, seq + [label]))
            if options:
                next_paths[label] = max(options, key=lambda x: x[0])
        paths = next_paths
    return max(paths.values(), key=lambda x: x[0])[1]


def candidates(r, bio):
    f = r.frame
    base = tags(len(r.words), r.spans)
    if f.target is None or f.exclude is None or f.target == f.exclude:
        return [(f, ["only"])]
    options = []
    for frame, swap in ((f, False), (replace(f, target=f.exclude, exclude=f.target), True)):
        roles = [s[:2] + {"target": "exclude", "exclude": "target"}.get(s[2:], s[2:]) if swap else s
                 for s in base]
        features = []
        for i, t in enumerate(roles):
            if t[2:] in ("target", "exclude"):
                features.extend([t + ":prev=" + r.words[i-1], t + ":bio=" + bio[i],
                                 t + ":context=" + " ".join(r.words[max(0, i-2):i])])
        options.append((frame, features))
    # Stable canonical order independent of the grammar preference.
    return sorted(options, key=lambda x: str(x[0].target))


def predict(r, model):
    bio = decode(r.words, model["sequence"])
    ranked = [(sum(model["rank"].get(k, 0) for k in fs), f) for f, fs in candidates(r, bio)]
    ranked.sort(key=lambda x: -x[0])
    margin = "single" if len(ranked) == 1 else "tie" if ranked[0][0] == ranked[1][0] else "ordered"
    return ranked[0][1], bio, margin


def fit(rows, passes):
    seq, rank = Counter(), Counter()
    for _ in range(passes):
        for r, _, gold in rows:
            guess = decode(r.words, seq)
            if guess != gold:
                for labels, sign in ((gold, 1), (guess, -1)):
                    for i, label in enumerate(labels):
                        for key in feats(r.words, i, labels[i-1] if i else "^", label):
                            seq[key] += sign
    for _ in range(passes):
        for r, gold, _ in rows:
            options = candidates(r, decode(r.words, seq))
            if len(options) == 1:
                continue
            best, fs = max(options, key=lambda x: sum(rank[k] for k in x[1]))
            if best != gold:
                rank.subtract(fs)
                rank.update(next(keys for f, keys in options if f == gold))
    return dict(sequence=dict(seq), rank=dict(rank), passes=passes)
