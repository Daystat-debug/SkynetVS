"""Pinned 0.8.9 in the read-only A1 sandbox. Input has no answers or scoring code."""
from pathlib import Path
import contextlib
import io
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "architecture_a1"))
from boundary import ROOT, isolate, load_model, require
from replay import fingerprint, replay, read


def main():
    profile, guard = isolate()
    controls = guard.controls()
    require(fingerprint() == "cb920c7ec2dd8495ab25aad9071a0ca6761d317c174f4dabb79b73e4c7705226", "runtime")
    model = load_model(Path(sys.argv[1]))
    sys.path.insert(0, str(ROOT))
    from modules import nlu
    nlu._MODEL = model
    tasks = json.load(sys.stdin)
    examples = [(k["intent"], s.strip().lower()) for k in read("data/intents.json")["intents"]
                for s in k["examples"]]
    all_text = [t for _, t in examples] + [item["text"] for item in tasks]
    with contextlib.redirect_stdout(io.StringIO()):
        norm = [nlu._norm(x) for x in all_text]
        labels = model.predict(norm)
        scores = model.predict_proba(norm)
        raw = [[str(label), round(float(max(probs)), 8)]
               for label, probs in zip(labels, scores, strict=True)]
        plan = [(f"train/{i}", text, {}) for i, (_, text) in enumerate(examples)]
        plan += [(item["id"], item["text"], {}) for item in tasks if item["mode"] == "command"]
        trace, times = replay(model, plan)
    require(not guard.denied and not profile.exists(), guard.denied)
    import sklearn
    print(json.dumps(dict(raw=raw, trace=trace, controls=controls, sklearn=sklearn.__version__,
                          classes=list(map(str, model.classes_)), timing=times), ensure_ascii=False))


if __name__ == "__main__":
    main()
