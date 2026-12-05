"""Evaluate without executing OS skills. The baseline model is read from the accepted ZIP."""
import hashlib
import io
import json
from pathlib import Path
import sys
from unittest.mock import patch
from zipfile import ZipFile

import joblib

src, prior, output = map(Path, sys.argv[1:])
sys.path.insert(0, str(src))
from modules import nlu
from modules.recording_intents import RECORDING_MODES
from tools.eval_nlu import TEST_CASES
from modules.command_understanding import understand_command_text
from modules.actions import Actions
from modules.action_error import ActionExecutionError
from modules.router import Router

assert hashlib.file_digest(prior.open("rb"), "sha256").hexdigest() == "b46c561702b251568d3d804384f2068be0514e14b864062a84d5a00615b7a560"
with ZipFile(prior) as z:
    baseline = joblib.load(io.BytesIO(z.read("SkynetVS/_internal/models/nlu_intent.joblib")))
    old_rows = json.loads(z.read("SkynetVS/_internal/data/intents.json"))["intents"]
current = nlu._load_model()
assert current is not None
fit = {s.casefold() for row in json.loads((src/"data/intents.json").read_bytes())["intents"] for s in row["examples"]}
cases = json.loads(Path(__file__).with_name("phrases.json").read_bytes())
calls = []
actions = Actions(audio=None, recording_action=calls.append)
router = Router(actions)
def understand(t):
    return understand_command_text(t, router=router, logger=None, whisper=None, stt=None,
                                   accept_conf=0.35, whisper_trigger_conf=0.5, print_func=None)
rows, failures = [], []
for expected, texts in cases.items():
    for text in texts:
        with patch.object(current, "predict", wraps=current.predict) as invoked:
            result = nlu.predict(text)
        understood = understand(text)
        i = result["intent"]
        unseen = text.casefold() not in fit
        positive = expected != "no_start"
        ok = (i == expected and unseen and invoked.called and result.get("_recording_model") is True
              if positive else i not in {"START_AUDIO_RECORDING", "START_SCREEN_RECORDING"})
        if positive:
            ok = ok and understood.decision.accepted and understood.meta.get("_recording_model") is True
            if ok:
                router.execute(understood.meta)
                ok = calls[-1] == expected
        else:
            ok = ok and not (understood.decision.accepted and understood.meta["intent"] in {
                "START_AUDIO_RECORDING", "START_SCREEN_RECORDING"})
        rows.append(dict(decision_intent=understood.meta.get("intent"), text=text, expected=expected, intent=i, fit_absent=unseen,
                         model_calls=invoked.call_count, confidence=round(result["confidence"],4), passed=ok))
        if not ok:
            failures.append(rows[-1])
with patch.object(nlu, "_load_model", return_value=None):
    assert all(nlu.predict(s)["intent"] not in RECORDING_MODES for k in RECORDING_MODES for s in cases[k])
with patch.object(nlu, "match_approved_voice_phrase", return_value="START_SCREEN_RECORDING"), \
     patch.object(nlu, "_load_model", return_value=None):
    assert not understand("запусти запись экрана").decision.accepted
try:
    actions.execute({"intent":"START_AUDIO_RECORDING", "slots":{}, "confidence":1.0})
except ActionExecutionError:
    pass
else:
    raise AssertionError("Action accepted a recording intent without model provenance")
assert len(calls) == sum(len(cases[k]) for k in RECORDING_MODES)
legacy = {}
for phrase, expected in {
    "запусти запись экрана": "START_SCREEN_RECORDING",
    "запусти записей экрана": "START_SCREEN_RECORDING",
    "запусти запись в экрана": "START_SCREEN_RECORDING",
    "запусти запись звука": "START_AUDIO_RECORDING",
    "останови запись": "STOP_RECORDING"
}.items():
    decision = understand(phrase)
    assert decision.decision.accepted and decision.meta.get("_recording_model") and decision.meta["intent"] == expected
    legacy[phrase] = expected
comparison = {}
for group, pairs in (("published_examples", [(s, row["intent"]) for row in old_rows for s in row["examples"]]),
                     ("existing_eval", [(c["text"], c.get("intent")) for c in TEST_CASES if c["group"] != "desktop"])):
    old_correct = new_correct = 0
    losses = []
    for t, expected in pairs:
        with patch.object(nlu, "_MODEL", baseline):
            old = nlu.predict(t)
        new = nlu.predict(t)
        old_correct += old["intent"] == expected
        new_correct += new["intent"] == expected
        if (old["intent"] == expected and new["intent"] != expected) or new["intent"] in RECORDING_MODES:
            losses.append(dict(text=t, expected=expected, old=old["intent"], new=new["intent"]))
    comparison[group] = dict(cases=len(pairs), old_correct=old_correct, new_correct=new_correct, losses=losses)
    failures.extend(losses)
report = dict(rows=rows, without_model="all positive cases refused", alias_without_model="refused", direct_without_model_marker="refused", routed_positive=len(calls), accepted_087_phrases=legacy, comparison=comparison, failures=failures)
output.write_text(json.dumps(report,indent=2,ensure_ascii=False), "utf8")
print(comparison, failures)
sys.exit(int(bool(failures)))
