"""Common decision policy and isolated, observable, one-turn virtual actions."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
from corpus import examples
from skynet_v2.semantics import Frame, read, TOKEN
from skynet_v2.interpret import interpret
from skynet_v2.ranking import predict, tags, fit

METHODS = ("rules", "classifier", "structured")


def train():
    rows = {k: [] for k in ("train", "dev", "cal", "tune")}
    for row in examples():
        r = read(row["text"])
        spans = []
        for role, begin, end in row["spans"]:
            tokens = list(TOKEN.finditer(row["text"]))
            a, = [i for i, t in enumerate(tokens) if t.start() == begin]
            b, = [i+1 for i, t in enumerate(tokens) if t.end() == end]
            spans.append((role, a, b))
        rows[row["split"]].append((r, Frame(*row["frame"]), tags(len(r.words), spans)))

    def evaluate(group, model):
        for r, f, truth in rows[group]:
            predicted, bio, bucket = predict(r, model)
            yield dict(bucket=bucket, correct=predicted == f, bio=bio, gold=truth,
                       dictionary=tags(len(r.words), r.spans), frame=predicted.fields(),
                       rule=r.frame.fields(), expected=f.fields())

    choices = []
    for passes in (1, 4, 8):
        model = fit(rows["train"], passes)
        dev = list(evaluate("dev", model))
        score = (sum(x["correct"] for x in dev), sum(x["bio"] == x["gold"] for x in dev), -passes)
        choices.append((score, model))
    best, model = max(choices, key=lambda x: x[0])
    report = {name: list(evaluate(name, model)) for name in rows}
    buckets = {}
    for key in ("single", "ordered", "tie"):
        sample = [x for x in report["cal"] if x["bucket"] == key]
        buckets[key] = dict(n=len(sample), probability=(1 + sum(x["correct"] for x in sample))/(2+len(sample)))

    def cost(threshold):
        return sum((0 if x["correct"] else 10) if buckets[x["bucket"]]["probability"] >= threshold
                   else 1 for x in report["tune"])
    grid = [.5, .7, .8, .9, .95]
    threshold = min(grid, key=lambda t: (cost(t), -t))
    model.update(buckets=buckets, threshold=threshold, schema="a3.1")
    return model, dict(dev_choices=[s for s, m in choices], splits=report,
                       tune_costs=[[t, cost(t)] for t in grid])


class Simulator:
    def __init__(self):
        self.calls, self.state = [], None

    def send(self, effect, fault):
        self.calls.append(effect)
        if fault != "silent":
            self.state = ["wrong", None] if fault == "wrong" else list(effect)
        return True  # deliberate false ACK on both fault controls

    def observe(self):
        return None if self.state is None else list(self.state)


def run(item, method, raw, model):
    record = interpret(item, method, raw, model)
    record.update(calls=[], observed=None, success=False)
    effect = record["effect"]
    if not effect:
        return record
    port = Simulator()
    ack = port.send(effect, item["fault"])
    seen = port.observe()
    record.update(calls=port.calls, observed=seen, success=seen == effect, ack=ack)
    return record
