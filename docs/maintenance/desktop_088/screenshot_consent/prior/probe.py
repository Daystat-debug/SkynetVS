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

src, archive, receipt, output = map(Path, sys.argv[1:])
def sha(path):
    with path.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
delivery=json.loads(receipt.read_bytes())
assert sha(archive)==delivery["sha256"]
assert subprocess.check_output(["git","diff","--name-only","HEAD"],cwd=src)==b""
assert subprocess.check_output(["git","rev-parse","HEAD^{tree}"],text=True,cwd=src).strip()==delivery["source_tree"]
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
cases=["Скриншот сейчас не нужен мне.","Скриншот не нужен сегодня.","Скриншот делать не нужно сейчас.",
       "Давай не будем делать скриншот.","Не вздумай делать скриншот.","Покажи мне пожалуйста предыдущий скриншот.","сделай скриншот"]

def observe(text):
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
    proc=cp.CommandProcessor(router=router,logger=FakeLogger(),whisper=None,stt=FakeSTT(),tts=FakeTTS(),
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
    def observe_prediction(xs):
        result=predict(xs)
        record["model"].append(dict(text=xs[0],top1=str(result[0]),confidence=float(max(pipe.predict_proba(xs)[0]))))
        return result
    def observe_guard(intent,value):
        rejected=guard(intent,value)
        record["guard_calls"].append(dict(intent=intent,text=value,rejected=rejected))
        return rejected
    with ExitStack() as stack:
        stack.enter_context(patch.object(actions,"execute",side_effect=observed_execute))
        stack.enter_context(patch.object(cp,"handle_command_runtime",side_effect=observe_runtime))
        stack.enter_context(patch.object(pipe,"predict",side_effect=observe_prediction))
        if guard:stack.enter_context(patch.object(cd,"rejects_screenshot_interpretation",side_effect=observe_guard))
        result=proc.process(text,immediate_label="immediate")
    record.update(processor_input_normalized=result.raw_text,final_text=result.final_text,intent=result.meta.get("intent"),
        confidence=result.meta.get("confidence"),reason=result.reason,screenshot_service_calls=shot.make_screenshot.call_count,
        mode_events=mode.events,guard_forced_SCREENSHOT=guard("SCREENSHOT",text) if guard else None)
    return record
report=dict(package=delivery["sha256"],tree=build["tree"],model_sha256=model_sha,accept_threshold=settings.nlu_accept_conf,
    reviewer_input=[observe(t) for t in cases],unpunctuated_input=[observe(t.lower().rstrip(".")) for t in cases])
output.write_text(json.dumps(report,indent=2,ensure_ascii=False),"utf8")
for r in report["reviewer_input"]:
    print(r["model"],r["intent"],r["final_text"],r["reason"],r["calls"],r["guard_forced_SCREENSHOT"],r["screenshot_service_calls"],r["mode_events"])
