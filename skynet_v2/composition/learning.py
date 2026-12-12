"""Two local multiclass perceptrons. Inference knows no rule lexicon or gold frames."""
from collections import Counter
from .observation import scan, groups, DEFAULT, OPEN, CLOSE, SET, STOP

LABELS = ("NONE", OPEN, CLOSE, SET, STOP)


def head_features(atoms, i, args):
    w = atoms[i].word
    domain = "clock" if any(a.kind=="timer" for a in atoms) else "app" if any(
        g[0]=="app" for g in args.values()) else "other"
    return ["bias", "word:"+w, "stem:"+w[:4], "tail:"+w[-2:], "pair:"+w+":"+domain,
            "stem-domain:"+w[:4]+":"+domain, "domain:"+domain]


def edge_features(atoms, i):
    left = [a.kind for a in atoms[:i] if a.kind not in ("prep","punct","noun","courtesy")]
    return ["prev:"+(left[-1] if left else "start"), "neg:"+str(left[-1:] == ["neg"]),
            "side:"+str("contrast" in left), "local:"+",".join(left[-2:])]


def scores(table, features, labels):
    return {label:sum(table.get(label+"|"+f,0) for f in features) for label in labels}


def update(weights, features, labels, truth):
    values = scores(weights,features,labels)
    predicted = max(values, key=values.get)
    if predicted != truth:
        for f in features:
            weights[truth+"|"+f] += 1
            weights[predicted+"|"+f] -= 1


def fit(lines):
    examples = []
    for line in lines:
        label,head,focus,text = line.split("\t")
        atoms = scan(text,DEFAULT)
        args = groups(atoms)
        if label not in LABELS or sum(a.word == head for a in atoms) != int(label != "NONE"):
            raise ValueError("annotation")
        if focus != "-" and not 0 <= int(focus) < len(args):
            raise ValueError("role")
        examples.append((atoms,args,label,head,focus))
    heads, edges = Counter(), Counter()
    for _ in range(8):
        for atoms,args,label,head,focus in examples:
            for i,a in enumerate(atoms):
                if a.kind == "word":
                    update(heads,head_features(atoms,i,args),LABELS,label if a.word == head else "NONE")
            if len(args) == 2:
                for j,i in enumerate(args):
                    update(edges,edge_features(atoms,i),("other","focus"),"focus" if str(j)==focus else "other")
    return dict(heads=dict(heads),edges=dict(edges),passes=8,rows=len(examples))


def learned_heads(model, atoms, args):
    for i,a in enumerate(atoms):
        if a.kind == "word":
            s = scores(model["heads"],head_features(atoms,i,args),LABELS)
            for label in LABELS[1:]:
                if s[label] > s["NONE"]:
                    yield i,label,s[label]-s["NONE"]


def learned_edge(model, atoms, i):
    s = scores(model["edges"],edge_features(atoms,i),("other","focus"))
    return s["focus"] - s["other"]
