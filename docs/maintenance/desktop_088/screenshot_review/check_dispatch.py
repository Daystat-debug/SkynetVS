"""Run the shipping processor with isolated action boundaries and record every dispatch and mode change."""
import argparse
import json
from pathlib import Path
import sys
from unittest.mock import Mock

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("src",type=Path)
parser.add_argument("output",type=Path)
args=parser.parse_args()
sys.path.insert(0,str(args.src))
from modules.command_processor import CommandProcessor
from modules.core.config import Settings
from modules.router import Router
from modules.reply_builder import build_reply_text
from tools.eval_command_processor import FakeLogger, FakeLearningMemory, FakeModeManager, FakeSTT, FakeTTS, CancelTimer
from tools.eval_nlu import TEST_CASES

here=Path(__file__).resolve().parent
settings=Settings.from_env()
def run(text):
    actions=Mock()
    actions.handle.return_value="Ответ исполнителя"
    router=Router(actions,settings=settings)
    mode=FakeModeManager()
    def boundary():
        service=Mock()
        service.prepare.side_effect=lambda *,intent,slots:intent
        return service
    timers,volume=boundary(),boundary()
    speech=[]
    def say(*args):
        speech.append(args[-1])
        return 1.0
    proc=CommandProcessor(router=router,logger=FakeLogger(),whisper=None,stt=FakeSTT(),tts=FakeTTS(),
                          settings=settings,learning_memory=FakeLearningMemory(),mode_manager=mode,
                          say_func=say,say_interruptible_func=say,
                          reply_text_func=lambda meta:build_reply_text(router=router,meta=meta,
                              accept_conf=settings.nlu_accept_conf,say_conf=settings.nlu_say_conf),
                          current_mode_name_func=lambda:"direct",cancel_cmd_timer_func=CancelTimer(),
                          timer_actions=timers,volume_actions=volume,print_func=None)
    result=proc.process(text,immediate_label="immediate")
    dispatch=[call.args[0]["intent"] for call in actions.execute.call_args_list]
    for service in (timers,volume):
        dispatch.extend(call.args[0] for call in service.execute.call_args_list)
    return dict(text=text,intent=result.meta.get("intent"),reason=result.reason,
                dispatch=dispatch,mode=mode.events,speech=speech)

suite=json.loads((here/"cases.json").read_bytes())
prior=json.loads((here.parent/"final_review/ambiguity.json").read_bytes())
cases={name:[run(t) for t in texts] for name,texts in suite.items()}
cases["review"]=[run(r["text"]) for r in prior]
corpus=json.loads((args.src/"data/intents.json").read_bytes())["intents"]
regression=sorted({s for row in corpus for s in row["examples"]} | {c["text"] for c in TEST_CASES}
                  | {s for ss in json.loads((here.parent/"phrases.json").read_bytes()).values() for s in ss})
cases["regression"]=[run(s) for s in regression]
args.output.write_text(json.dumps(cases,indent=2,ensure_ascii=False),"utf8")
