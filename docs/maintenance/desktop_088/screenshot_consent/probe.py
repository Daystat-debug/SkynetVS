"""Read the candidate ZIP in memory and observe command decisions and terminal action calls."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, patch
from zipfile import ZipFile
from contextlib import ExitStack
from dataclasses import asdict
import joblib

src, archive, output = map(Path, sys.argv[1:4])
expected_tree = sys.argv[4]
here = Path(__file__).resolve().parent
receipt = here.parent / "screenshot_review/delivery.json"
def sha(path):
    with path.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
delivery=json.loads(receipt.read_bytes())
assert sha(archive)==delivery["sha256"]
assert subprocess.check_output(["git","diff","--name-only","HEAD"],cwd=src)==b""
assert subprocess.check_output(["git","rev-parse","HEAD^{tree}"],text=True,cwd=src).strip()==expected_tree
with ZipFile(archive) as z:
    internal="SkynetVS/_internal/"
    build=json.loads(z.read(internal+"desktop-build.json"))
    model=z.read(internal+"models/nlu_intent.joblib")
    model_sha=hashlib.sha256(model).hexdigest()
    assert model_sha==build["sha256"]["models/nlu_intent.joblib"]
    assert build["tree"]==delivery["source_tree"] and build["commit"]==delivery["source_commit"]
sys.path.insert(0,str(src))
from modules import nlu,command_decision as cd,command_processor as cp
from modules.actions import Actions
from modules.router import Router
from modules.reply_builder import build_reply_text
from modules.core.config import Settings
from tools.eval_command_processor import FakeLogger,FakeLearningMemory,FakeModeManager,FakeSTT,FakeTTS,CancelTimer
settings=Settings.from_env()
pipe=nlu._MODEL=joblib.load(io.BytesIO(model))
guard=getattr(cd,"rejects_screenshot_interpretation",None)
from modules import command_understanding as cu
from modules.stt_refinement import SttRefinementResult

def observe(text, alternative=None, normalized=None, whisper_text=None):
    record={"input":text,"calls":[],"model":[],"guard_calls":[]}
    shot=Mock()
    actions=Actions(audio=None,screenshot_service=shot)
    router=Router(actions,settings=settings)
    execute=actions.execute
    def observed_execute(meta):
        intent=meta.get("intent")
        record["calls"].append({"boundary":"Actions.execute","intent":intent})
        if intent=="SCREENSHOT":return execute(meta)
    mode=FakeModeManager()
    def boundary(label):
        obj=Mock()
        obj.prepare.side_effect=lambda *,intent,slots:intent
        obj.execute.side_effect=lambda intent:record["calls"].append({"boundary":label,"intent":intent})
        return obj
    def say(*args):return 1.0
    stt = FakeSTT()
    whisper = None
    if whisper_text is not None:
        stt.last_utterance_audio = bytes(3200)
        whisper = Mock()
        whisper.refine_pcm.return_value = whisper_text
    proc=cp.CommandProcessor(router=router,logger=FakeLogger(),whisper=whisper,stt=stt,tts=FakeTTS(),
          settings=settings,learning_memory=FakeLearningMemory(),mode_manager=mode,
          say_func=say,say_interruptible_func=say,reply_text_func=lambda m:build_reply_text(router=router,meta=m,
                accept_conf=settings.nlu_accept_conf,say_conf=settings.nlu_say_conf),
          current_mode_name_func=lambda:"direct",cancel_cmd_timer_func=CancelTimer(),
          timer_actions=boundary("timer"),volume_actions=boundary("volume"),print_func=None)
    runtime=cp.handle_command_runtime
    def observe_runtime(**kw):
        record.update(decision=asdict(kw["decision"]),outcome=kw["outcome"].kind)
        return runtime(**kw)
    predict=pipe.predict
    def refine(**kw):
        record["before_refinement"] = kw["original_text"]
        if alternative is None:
            result = native_refine(**kw)
            if whisper_text is not None:
                record["native_refinement"] = {"offered": whisper_text, "reason": result.reason,
                                               "changed": result.changed, "candidate": result.candidate_text}
            return result
        # Supply a transcription result, then let the exact model classify it.
        refined = kw["norm_func"](alternative)
        meta = kw["predict_func"](refined)
        return SttRefinementResult(refined, meta, True, "fixture", refined, meta)
    native_refine = cu.maybe_refine_with_whisper
    def observe_prediction(xs):
        result=predict(xs)
        record["model"].append(dict(text=xs[0],top1=str(result[0]),confidence=float(max(pipe.predict_proba(xs)[0]))))
        return result
    def observe_guard(intent,value):
        rejected=guard(intent,value)
        record["guard_calls"].append(dict(intent=intent,text=value,rejected=rejected))
        return rejected
    with ExitStack() as stack:
        stack.enter_context(patch.object(cu,"maybe_refine_with_whisper",side_effect=refine))
        if normalized is not None:
            # Exercise disagreement among all three adopted text representations.
            stack.enter_context(patch.object(cu, "needs_normalization_retry", return_value=True))
            stack.enter_context(patch.object(cu, "normalize_command_text", return_value=(normalized, True)))
            stack.enter_context(patch.object(cu, "should_use_retry_result", return_value=True))
        replies = stack.enter_context(patch.object(actions,"handle",return_value="Ответ исполнителя"))
        stack.enter_context(patch.object(actions,"execute",side_effect=observed_execute))
        stack.enter_context(patch.object(cp,"handle_command_runtime",side_effect=observe_runtime))
        stack.enter_context(patch.object(pipe,"predict",side_effect=observe_prediction))
        if guard:stack.enter_context(patch.object(cd,"rejects_screenshot_interpretation",side_effect=observe_guard))
        result=proc.process(text,immediate_label="immediate")
    record.update(processor_input_normalized=result.raw_text,final_text=result.final_text,intent=result.meta.get("intent"),
        confidence=result.meta.get("confidence"),reason=result.reason,screenshot_service_calls=shot.make_screenshot.call_count,
        mode_events=mode.events,guard_forced_SCREENSHOT=guard("SCREENSHOT",text) if guard else None)
    record["reply_intents"] = [c.args[0].get("intent") for c in replies.call_args_list]
    return record
def read(path):
    return json.loads(path.read_bytes())

if sys.argv[5:6] == ["phrases"]:
    rows = [observe(text) for text in read(Path(sys.argv[6]))]
    output.write_text(json.dumps(dict(tree=expected_tree, model_sha256=model_sha,
                                      package=delivery["sha256"], rows=rows),
                                 ensure_ascii=False, indent=2), "utf8")
    sys.exit(0)

if sys.argv[5:] == ["native"]:
    rows = [observe(t, whisper_text=alt) for t,alt in read(here / "native_inputs.json")]
    output.write_text(json.dumps(rows,ensure_ascii=False,indent=2),"utf8")
    sys.exit(0)

additional = read(here / "additional.json")
prior = read(here / "prior/current.json")
historical = read(here / "prior/after.json")
validation = read(here.parent / "screenshot_review/cases.json")
suites = {**validation,
          "review13": [r["text"] for r in read(here.parent / "final_review/ambiguity.json")],
          "review7": [r["input"] for r in prior["reviewer_input"]],
          "review7_plain": [r["input"] for r in prior["unpunctuated_input"]],
          **{"new_" + k: v for k,v in additional.items() if k != "refinement"},
          "regression": [r["text"] for r in historical["regression"]]}
assert len(suites["regression"]) == len(set(suites["regression"])) == 893
report = dict(package=delivery["sha256"], tree=expected_tree, model_sha256=model_sha,
              accept_threshold=settings.nlu_accept_conf,
              corpus_sha256=sha(here / "additional.json"))
report["suites"] = {name:[observe(t) for t in texts] for name,texts in suites.items()}
report["suites"]["refinement"] = [observe(t, alt) for t,alt,_ in additional["refinement"]]
report["suites"]["transcripts"] = [observe(t, alt, norm) for t,norm,alt,_ in read(here / "transcripts.json")]
output.write_text(json.dumps(report,indent=2,ensure_ascii=False), "utf8")
